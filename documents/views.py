import hashlib

from django.conf import settings
from django.utils import timezone as tz
from rest_framework import viewsets, permissions, parsers, status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from academic.models import StudentProfile
from accounts.permissions import IsStudent, IsStudentOrServiceExamen
from .models import ArchiveDossier, AnnotationDocument, Document, LogEntry, Memoire, SignaturePV, _gen_numero_registre
from .serializers import DocumentSerializer, MemoireSerializer, MemoireVerificationSerializer

_ARCHIVE_ROLES = ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN')
_ROLE_FIELD_MAP = {
    'PRESIDENT':            'pv_signe_president',
    'EXAMINATEUR':          'pv_signe_examinateur',
    'DIRECTEUR':            'pv_signe_directeur',
    'DIRECTEUR_ACADEMIQUE': 'pv_signe_directeur_academique',
}


def _role_autorise(user, arch, role):
    """True si `user` est habilité à apposer la signature `role` sur ce dossier."""
    if role == 'DIRECTEUR_ACADEMIQUE':
        return user.role in ('ADMIN_ACADEMIC', 'SYSADMIN')
    try:
        s = arch.etudiant.soutenance
    except Exception:
        return False
    if role == 'PRESIDENT':
        return s.president_id == user.id
    if role == 'EXAMINATEUR':
        return s.examinateur_id == user.id
    if role == 'DIRECTEUR':
        return s.directeur_memoire_id == user.id
    return False

class MemoireViewSet(viewsets.ModelViewSet):
    serializer_class = MemoireSerializer
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]

    def get_permissions(self):
        if self.action == 'create':
            return [IsStudent()]
        elif self.action in ['update', 'partial_update', 'destroy']:
            return [IsStudentOrServiceExamen()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user

        if user.role == 'STUDENT':
            return Memoire.objects.filter(etudiant__user=user)
        if user.role in ['CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN']:
            return Memoire.objects.all()

        return Memoire.objects.none()

    def perform_create(self, serializer):
        student = StudentProfile.objects.get(user=self.request.user)
        serializer.save(etudiant=student)

class UploadMemoireView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if request.user.role != 'STUDENT':
            return Response({'error': 'Seuls les étudiants peuvent uploader'}, status=403)

        student = StudentProfile.objects.get(user=request.user)

        type_doc = request.data.get('type_document', 'memoire')

        last_doc = Document.objects.filter(
            etudiant=student,
            type_document=type_doc
        ).order_by('-version').first()

        next_version = (last_doc.version + 1) if last_doc else 1

        document = Document.objects.create(
            etudiant=student,
            type_document=type_doc,
            fichier=request.data.get('fichier'),
            version=next_version
        )

        LogEntry.objects.create(
            utilisateur=request.user,
            action='UPLOAD',
            objet_type='Document',
            objet_id=document.id,
            details={'version': next_version}
        )

        # Premier dépôt → notifier l'examinateur assigné au thème
        if next_version == 1 and type_doc == 'memoire':
            from academic.models import ThemeSoutenance
            from accounts.models import Notification
            theme = ThemeSoutenance.objects.filter(
                etudiant=student
            ).order_by('-date_soumission').first()
            if theme and theme.examinateur_assigne:
                etudiant_nom = request.user.get_full_name() or request.user.username
                matricule = student.matricule or 'N/A'
                Notification.objects.create(
                    destinataire=theme.examinateur_assigne,
                    titre=f'[Premier dépôt] {etudiant_nom}',
                    message=(
                        f"{etudiant_nom} ({matricule}) vient de déposer son mémoire pour la première fois. "
                        f"Veuillez procéder à l'analyse (plagiat, IA) du document."
                    ),
                    type_notif='MESSAGE',
                    lien='/examen',
                )

        return Response(DocumentSerializer(document).data, status=201)
    
class VerifierMemoireView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, memoire_id):
        allowed_roles = ['CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN']

        if not hasattr(request.user, 'role') or request.user.role not in allowed_roles:
            return Response({'error': 'Non autorisé'}, status=403)

        try:
            memoire = Memoire.objects.get(id=memoire_id)
        except Memoire.DoesNotExist:
            return Response({'error': 'Mémoire introuvable'}, status=404)

        serializer = MemoireVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        memoire.verifie_anti_plagiat = data['verifie_anti_plagiat']
        memoire.score_similarite = data.get('score_similarite', 0.0)
        memoire.save()

        LogEntry.objects.create(
            utilisateur=request.user,
            action='VALIDATE',
            objet_type='Memoire',
            objet_id=memoire.id,
            details=data
        )

        return Response({
            'message': 'Mémoire vérifié',
            'score': memoire.score_similarite
        }, status=200)


# ══════════════════════════════════════════════════════════════════════════
# ARCHIVES DOSSIERS
# ══════════════════════════════════════════════════════════════════════════

def _serialize_archive(arch, request=None):
    """Sérialisation légère d'une ArchiveDossier."""
    etudiant = arch.etudiant
    user     = etudiant.user
    memoire  = arch.memoire_final

    try:
        memoire_url = request.build_absolute_uri(memoire.fichier.url) if (request and memoire) else None
    except Exception:
        memoire_url = None

    try:
        pv_url = request.build_absolute_uri(arch.pv_fichier.url) if (request and arch.pv_fichier) else None
    except Exception:
        pv_url = None

    # Infos soutenance (jury + date + titre)
    soutenance_info = None
    try:
        s = etudiant.soutenance
        soutenance_info = {
            'date':        s.date_soutenance.strftime('%d/%m/%Y à %H:%M'),
            'titre_theme': s.theme.titre if s.theme else '',
            'president':   s.president.get_full_name() if s.president else '',
            'examinateur': s.examinateur.get_full_name() if s.examinateur else '',
            'directeur':   s.directeur_memoire.get_full_name() if s.directeur_memoire else '',
            'salle':       str(s.salle) if s.salle else '',
        }
    except Exception:
        soutenance_info = None

    # Signatures électroniques (une par rôle, 4 emplacements fixes)
    existantes = {sig.role: sig for sig in arch.signatures.select_related('signataire').all()}
    signatures = []
    peut_signer = []
    for role_code, role_label in SignaturePV.ROLE_CHOICES:
        sig = existantes.get(role_code)
        signatures.append({
            'role':              role_code,
            'role_label':        role_label,
            'signe':             sig is not None,
            'signataire':        (sig.signataire.get_full_name() or sig.signataire.username) if sig else None,
            'code_verification': sig.code_verification if sig else None,
            'date_signature':    sig.date_signature.isoformat() if sig else None,
        })
        if sig is None and request and getattr(request, 'user', None) and request.user.is_authenticated:
            if _role_autorise(request.user, arch, role_code):
                peut_signer.append(role_code)

    return {
        'id':            arch.id,
        'code_archive':  arch.code_archive,
        'statut':        arch.statut,
        'statut_label':  arch.get_statut_display(),
        'nb_signatures': arch.nb_signatures,
        'etudiant': {
            'id':        etudiant.id,
            'matricule': etudiant.matricule,
            'nom':       user.last_name,
            'prenom':    user.first_name,
            'filiere':   str(etudiant.filiere) if etudiant.filiere else '',
        },
        'memoire': {
            'id':      memoire.id if memoire else None,
            'version': memoire.version if memoire else None,
            'url':     memoire_url,
        } if memoire else None,
        'pv': {
            'url':                        pv_url,
            'signe_president':            arch.pv_signe_president,
            'signe_examinateur':          arch.pv_signe_examinateur,
            'signe_directeur':            arch.pv_signe_directeur,
            'signe_directeur_academique': arch.pv_signe_directeur_academique,
        },
        'signatures':      signatures,
        'peut_signer':     peut_signer,
        'note_finale':     arch.note_finale,
        'mention':         arch.mention,
        'commentaire':     arch.commentaire,
        'specialite':      arch.specialite,
        'promotion':       arch.promotion,
        'ville_soutenance':arch.ville_soutenance,
        'jury_details': {
            'president':   {'grade': arch.president_grade,   'etablissement': arch.president_etablissement},
            'examinateur': {'grade': arch.examinateur_grade, 'etablissement': arch.examinateur_etablissement},
            'membre2':     {'nom': arch.membre2_nom, 'grade': arch.membre2_grade, 'etablissement': arch.membre2_etablissement},
            'directeur':   {'grade': arch.directeur_grade,   'etablissement': arch.directeur_etablissement},
        },
        'digne_memoire':        arch.digne_memoire,
        'niveau_scientifique':  arch.niveau_scientifique,
        'niveau_scientifique_label': arch.get_niveau_scientifique_display() if arch.niveau_scientifique else '',
        'rapport_scientifique': arch.rapport_scientifique,
        'decision_jury':        arch.decision_jury,
        'decision_jury_label':  arch.get_decision_jury_display() if arch.decision_jury else '',
        'jury_signatures_completes': arch.jury_signatures_completes,
        'valide_service_examen':     arch.valide_service_examen,
        'valide_par_examen':         arch.valide_par_examen.get_full_name() if arch.valide_par_examen else None,
        'date_validation_examen':    arch.date_validation_examen.isoformat() if arch.date_validation_examen else None,
        'numero_registre':           arch.numero_registre,
        'date_enregistrement':       arch.date_enregistrement.isoformat() if arch.date_enregistrement else None,
        'numero_registre_manuel':    arch.numero_registre_manuel,
        'peut_valider_examen': bool(
            request and getattr(request, 'user', None) and request.user.is_authenticated
            and request.user.role in _ARCHIVE_ROLES
            and arch.jury_signatures_completes and not arch.valide_service_examen
        ),
        'date_archivage':  arch.date_archivage.isoformat(),
        'date_cloture':    arch.date_cloture.isoformat() if arch.date_cloture else None,
        'archive_par':     arch.archive_par.get_full_name() if arch.archive_par else None,
        'soutenance_info': soutenance_info,
    }


class ListeArchivesView(APIView):
    """GET /api/archives/ — liste tous les dossiers archivés (tous les utilisateurs connectés)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        statut = request.query_params.get('statut')
        qs = ArchiveDossier.objects.select_related(
            'etudiant__user', 'etudiant__filiere', 'memoire_final', 'archive_par',
            'etudiant__soutenance__theme',
            'etudiant__soutenance__president',
            'etudiant__soutenance__examinateur',
            'etudiant__soutenance__directeur_memoire',
            'etudiant__soutenance__salle',
        ).order_by('-date_archivage')

        if statut:
            qs = qs.filter(statut=statut)

        return Response([_serialize_archive(a, request) for a in qs])


class CreerArchiveView(APIView):
    """POST /api/archives/ — crée un dossier d'archive pour un étudiant (SE, DA)."""
    permission_classes = [permissions.IsAuthenticated]
    parser_classes     = [MultiPartParser, FormParser]

    def post(self, request):
        if request.user.role not in _ARCHIVE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=status.HTTP_403_FORBIDDEN)

        etudiant_id = request.data.get('etudiant_id')
        if not etudiant_id:
            return Response({'detail': 'etudiant_id requis.'}, status=400)

        try:
            etudiant = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        if ArchiveDossier.objects.filter(etudiant=etudiant).exists():
            return Response({'detail': 'Un dossier d\'archive existe déjà pour cet étudiant.'}, status=409)

        # Dernier mémoire validé
        memoire_final = Document.objects.filter(
            etudiant=etudiant, type_document='memoire'
        ).order_by('-version').first()

        arch = ArchiveDossier.objects.create(
            etudiant      = etudiant,
            memoire_final = memoire_final,
            note_finale   = request.data.get('note_finale') or None,
            mention       = request.data.get('mention', ''),
            commentaire   = request.data.get('commentaire', ''),
            archive_par   = request.user,
        )

        if 'pv_fichier' in request.FILES:
            arch.pv_fichier = request.FILES['pv_fichier']
            arch.save()

        LogEntry.objects.create(
            utilisateur=request.user, action='ARCHIVE',
            objet_type='ArchiveDossier', objet_id=arch.id,
            details={'code_archive': arch.code_archive},
        )

        return Response(_serialize_archive(arch, request), status=status.HTTP_201_CREATED)


class DetailArchiveView(APIView):
    """GET /api/archives/<id>/ — détail d'un dossier d'archive (tous les utilisateurs connectés)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, arch_id):
        try:
            arch = ArchiveDossier.objects.select_related(
                'etudiant__user', 'etudiant__filiere', 'memoire_final', 'archive_par'
            ).get(id=arch_id)
        except ArchiveDossier.DoesNotExist:
            return Response({'detail': 'Archive introuvable.'}, status=404)
        return Response(_serialize_archive(arch, request))


class SignerPVView(APIView):
    """
    PATCH /api/archives/<id>/signer/ — mise à jour des informations du PV
    par la Direction Académique / Service Examen (note, mention, composition
    du jury, évaluation). Les signatures elles-mêmes ne se posent plus ici :
    voir SignerNumeriqueView, qui exige le mot de passe du signataire.
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes     = [MultiPartParser, FormParser]

    _TEXT_FIELDS = (
        'note_finale', 'mention', 'commentaire',
        'specialite', 'promotion', 'ville_soutenance',
        'president_grade', 'president_etablissement',
        'examinateur_grade', 'examinateur_etablissement',
        'membre2_nom', 'membre2_grade', 'membre2_etablissement',
        'directeur_grade', 'directeur_etablissement',
        'niveau_scientifique', 'rapport_scientifique', 'decision_jury',
    )

    def patch(self, request, arch_id):
        if request.user.role not in _ARCHIVE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            arch = ArchiveDossier.objects.get(id=arch_id)
        except ArchiveDossier.DoesNotExist:
            return Response({'detail': 'Archive introuvable.'}, status=404)

        data = request.data
        for field in self._TEXT_FIELDS:
            if field not in data:
                continue
            value = data[field]
            if field == 'note_finale':
                value = value or None
            setattr(arch, field, value)

        if 'digne_memoire' in data:
            raw = str(data['digne_memoire'])
            arch.digne_memoire = None if raw == '' else raw.lower() in ('true', '1')

        if 'pv_fichier' in request.FILES:
            arch.pv_fichier = request.FILES['pv_fichier']

        arch.save()

        LogEntry.objects.create(
            utilisateur=request.user, action='UPDATE',
            objet_type='ArchiveDossier', objet_id=arch.id,
            details={'champs_modifies': [f for f in self._TEXT_FIELDS if f in data]},
        )
        return Response(_serialize_archive(arch, request))


class SignerNumeriqueView(APIView):
    """
    POST /api/archives/<id>/signer-numerique/
    Signature électronique individuelle : le signataire (président, membre du
    jury, directeur de mémoire ou directeur académique pour le visa) confirme
    son mot de passe de compte. Un code de vérification horodaté, lié à son
    identité et au dossier, est alors généré et imprimé sur le PV — consultable
    publiquement via /api/archives/verifier/<code>/.
    Body: { role: 'PRESIDENT'|'EXAMINATEUR'|'DIRECTEUR'|'DIRECTEUR_ACADEMIQUE', password }
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, arch_id):
        role     = request.data.get('role')
        password = request.data.get('password') or ''

        if role not in _ROLE_FIELD_MAP:
            return Response({'detail': 'Rôle de signature invalide.'}, status=400)

        try:
            arch = ArchiveDossier.objects.select_related('etudiant__soutenance').get(id=arch_id)
        except ArchiveDossier.DoesNotExist:
            return Response({'detail': 'Archive introuvable.'}, status=404)

        if not _role_autorise(request.user, arch, role):
            return Response({'detail': "Vous n'êtes pas habilité à signer ce rôle sur ce dossier."}, status=403)

        if SignaturePV.objects.filter(archive=arch, role=role).exists():
            return Response({'detail': 'Ce rôle a déjà été signé.'}, status=409)

        if not password or not request.user.check_password(password):
            return Response({'detail': 'Mot de passe incorrect.'}, status=400)

        empreinte = f"{arch.code_archive}|{role}|{request.user.id}|{tz.now().isoformat()}|{settings.SECRET_KEY}"
        code = hashlib.sha256(empreinte.encode()).hexdigest()[:12].upper()

        SignaturePV.objects.create(
            archive=arch, role=role, signataire=request.user, code_verification=code,
        )

        setattr(arch, _ROLE_FIELD_MAP[role], True)
        arch.save()

        LogEntry.objects.create(
            utilisateur=request.user, action='UPDATE',
            objet_type='ArchiveDossier', objet_id=arch.id,
            details={'signature_role': role, 'code_verification': code},
        )

        # Dès que les 3 signatures du jury (président, examinateur, directeur)
        # sont réunies, le dossier passe en attente de validation — le
        # Service Examen est notifié qu'il doit le valider et l'enregistrer.
        if role in ('PRESIDENT', 'EXAMINATEUR', 'DIRECTEUR') and arch.jury_signatures_completes:
            from accounts.models import User, Notification
            etudiant_nom = arch.etudiant.user.get_full_name() or arch.etudiant.user.username
            for se in User.objects.filter(role='CHEF_SERVICE_EXAM', is_active=True):
                Notification.objects.create(
                    destinataire=se,
                    titre='PV prêt pour validation',
                    message=(
                        f"Le PV de soutenance de {etudiant_nom} ({arch.code_archive}) est "
                        f"entièrement signé par le jury. Merci de le valider et de l'enregistrer."
                    ),
                    type_notif='SOUTENANCE',
                    lien='/archive',
                )

        return Response(_serialize_archive(arch, request), status=201)


class ValiderServiceExamenView(APIView):
    """
    POST /api/archives/<id>/valider-examen/
    Le Service Examen valide le PV une fois les 3 signatures du jury
    (président, examinateur, directeur) réunies, puis l'enregistre dans le
    registre électronique (numéro auto-généré) — la référence du registre
    papier tenu en parallèle peut être renseignée dans le même geste.
    Body (optionnel): { numero_registre_manuel: str }
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, arch_id):
        if request.user.role not in _ARCHIVE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            arch = ArchiveDossier.objects.get(id=arch_id)
        except ArchiveDossier.DoesNotExist:
            return Response({'detail': 'Archive introuvable.'}, status=404)

        if not arch.jury_signatures_completes:
            return Response(
                {'detail': "Les 3 signatures du jury (président, examinateur, directeur) ne sont pas toutes réunies."},
                status=400,
            )
        if arch.valide_service_examen:
            return Response({'detail': 'Ce dossier est déjà validé et enregistré.'}, status=409)

        arch.valide_service_examen  = True
        arch.valide_par_examen      = request.user
        arch.date_validation_examen = tz.now()
        arch.numero_registre        = _gen_numero_registre()
        arch.date_enregistrement    = tz.now()
        manuel = (request.data.get('numero_registre_manuel') or '').strip()
        if manuel:
            arch.numero_registre_manuel = manuel
        arch.save()

        LogEntry.objects.create(
            utilisateur=request.user, action='VALIDATE',
            objet_type='ArchiveDossier', objet_id=arch.id,
            details={
                'numero_registre':        arch.numero_registre,
                'numero_registre_manuel': arch.numero_registre_manuel,
            },
        )

        from accounts.models import Notification
        Notification.objects.create(
            destinataire=arch.etudiant.user,
            titre='PV de soutenance validé et enregistré',
            message=(
                f"Votre PV de soutenance a été validé par le Service Examen et "
                f"enregistré sous le numéro {arch.numero_registre}."
            ),
            type_notif='SOUTENANCE',
            lien='/archive',
        )

        return Response(_serialize_archive(arch, request), status=200)


class VerifierCodePVView(APIView):
    """
    GET /api/archives/verifier/<code>/ — vérification publique d'un code de
    signature imprimé sur un PV, sans authentification (comme un code de
    vérification de diplôme).
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, code):
        try:
            sig = SignaturePV.objects.select_related(
                'archive__etudiant__user', 'signataire'
            ).get(code_verification=code.upper())
        except SignaturePV.DoesNotExist:
            return Response({'valide': False, 'detail': 'Code de vérification inconnu.'}, status=404)

        return Response({
            'valide':         True,
            'code_archive':   sig.archive.code_archive,
            'etudiant':       sig.archive.etudiant.user.get_full_name(),
            'role':           sig.get_role_display(),
            'signataire':     sig.signataire.get_full_name() or sig.signataire.username,
            'date_signature': sig.date_signature.isoformat(),
        })


class EtudiantsSansArchiveView(APIView):
    """GET /api/archives/etudiants-disponibles/ — étudiants sans archive (pour créer)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in _ARCHIVE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)

        archived_ids = ArchiveDossier.objects.values_list('etudiant_id', flat=True)
        etudiants = StudentProfile.objects.exclude(id__in=archived_ids).select_related('user', 'filiere')

        result = []
        for e in etudiants:
            memoire = Document.objects.filter(
                etudiant=e, type_document='memoire'
            ).order_by('-version').first()
            result.append({
                'id':        e.id,
                'matricule': e.matricule,
                'nom':       e.user.last_name,
                'prenom':    e.user.first_name,
                'filiere':   str(e.filiere) if e.filiere else '',
                'memoire_depose': bool(memoire),
                'memoire_valide': memoire.est_valide if memoire else False,
            })
        return Response(result)


# ══════════════════════════════════════════════════════════════════════════
# ANNOTATIONS INLINE
# ══════════════════════════════════════════════════════════════════════════

_ANNOTATION_WRITE_ROLES = ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM')


def _serialize_annotation(ann):
    return {
        'id':           ann.id,
        'document':     ann.document_id,
        'annotateur':   ann.annotateur.get_full_name() or ann.annotateur.username,
        'page':         ann.page,
        'x_pct':        ann.x_pct,
        'y_pct':        ann.y_pct,
        'texte':        ann.texte,
        'couleur':      ann.couleur,
        'est_resolu':   ann.est_resolu,
        'date_creation': ann.date_creation.isoformat(),
    }


class AnnotationListCreateView(APIView):
    """
    GET  /api/documents/<doc_id>/annotations/  — étudiant + directeur/admin
    POST /api/documents/<doc_id>/annotations/  — directeur/admin pose une annotation
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_doc(self, doc_id, user):
        try:
            doc = Document.objects.select_related('etudiant__user').get(id=doc_id)
        except Document.DoesNotExist:
            return None, Response({'detail': 'Document introuvable.'}, status=404)
        # Étudiant ne peut voir que son propre mémoire
        if user.role == 'STUDENT' and doc.etudiant.user != user:
            return None, Response({'detail': 'Non autorisé.'}, status=403)
        return doc, None

    def get(self, request, doc_id):
        doc, err = self._get_doc(doc_id, request.user)
        if err:
            return err
        anns = AnnotationDocument.objects.filter(document=doc).select_related('annotateur')
        return Response([_serialize_annotation(a) for a in anns])

    def post(self, request, doc_id):
        if request.user.role not in _ANNOTATION_WRITE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)
        doc, err = self._get_doc(doc_id, request.user)
        if err:
            return err
        from academic.views import _peut_acceder_document
        if not _peut_acceder_document(request.user, doc):
            return Response(
                {'detail': 'Accès refusé. Vous n\'êtes pas assigné à cet étudiant.'},
                status=403,
            )

        data = request.data
        required = ('page', 'x_pct', 'y_pct', 'texte')
        if not all(k in data for k in required):
            return Response({'detail': f'Champs requis : {", ".join(required)}'}, status=400)

        ann = AnnotationDocument.objects.create(
            document=doc,
            annotateur=request.user,
            page=int(data['page']),
            x_pct=float(data['x_pct']),
            y_pct=float(data['y_pct']),
            texte=data['texte'],
            couleur=data.get('couleur', '#FF0000'),
        )
        return Response(_serialize_annotation(ann), status=201)


class AnnotationDetailView(APIView):
    """PATCH /api/annotations/<pk>/ — résoudre ou modifier | DELETE"""
    permission_classes = [permissions.IsAuthenticated]

    def _get(self, pk):
        try:
            return AnnotationDocument.objects.get(pk=pk)
        except AnnotationDocument.DoesNotExist:
            return None

    def patch(self, request, pk):
        ann = self._get(pk)
        if not ann:
            return Response({'detail': 'Introuvable.'}, status=404)
        # Seul l'auteur ou un admin peut modifier
        if ann.annotateur != request.user and request.user.role not in ('ADMIN_ACADEMIC', 'SYSADMIN',):
            return Response({'detail': 'Non autorisé.'}, status=403)
        for field in ('texte', 'couleur', 'est_resolu'):
            if field in request.data:
                setattr(ann, field, request.data[field])
        ann.save()
        return Response(_serialize_annotation(ann))

    def delete(self, request, pk):
        ann = self._get(pk)
        if not ann:
            return Response({'detail': 'Introuvable.'}, status=404)
        if ann.annotateur != request.user and request.user.role not in ('ADMIN_ACADEMIC', 'SYSADMIN',):
            return Response({'detail': 'Non autorisé.'}, status=403)
        ann.delete()
        return Response(status=204)
