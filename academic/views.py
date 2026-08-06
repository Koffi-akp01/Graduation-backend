from pathlib import Path

from django.db import models
from django.http import HttpResponse, FileResponse
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from django.utils import timezone as tz
from .models import (
    StudentProfile, ThemeSoutenance, UniteEnseignement, Filiere,
    AffectationDirecteur, NoteEtudiant, Rattrapage, Message, RendezVous,
    SuiviMemoireEtape, creer_etapes_suivi,
)
from .serializers import (
    StudentProfileSerializer, ThemeSoutenanceSerializer,
    AffectationDirecteurSerializer, NoteEtudiantSerializer, RattrapageSerializer,
    UniteEnseignementSerializer, FiliereSerializer,
    MessageSerializer, RendezVousSerializer,
)
from .ai_detection import extract_text, analyse_ai, analyse_plagiat

_ANALYSE_ROLES = (
    'ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM',
    'EXAMINER', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER',
)


# ── Helper ─────────────────────────────────────────────────────────────────

def get_student_or_none(user):
    if user.role != 'STUDENT':
        return None
    try:
        return StudentProfile.objects.get(user=user)
    except StudentProfile.DoesNotExist:
        return None


# ══════════════════════════════════════════════════════════════════════════
# THÈMES
# ══════════════════════════════════════════════════════════════════════════

class ThemeListCreateView(APIView):
    """
    GET  → Direction/Admin : tous les thèmes  |  Étudiant : le sien.
    POST → Étudiant : soumettre un thème.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        role = request.user.role
        if role in ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            qs = ThemeSoutenance.objects.all().order_by('-date_soumission')
        elif role == 'STUDENT':
            student = get_student_or_none(request.user)
            if not student:
                return Response({'detail': 'Profil étudiant introuvable.'}, status=404)
            qs = ThemeSoutenance.objects.filter(etudiant=student).order_by('-date_soumission')
        else:
            qs = ThemeSoutenance.objects.none()
        return Response(ThemeSoutenanceSerializer(qs, many=True).data)

    def post(self, request):
        role = request.user.role
        if role == 'STUDENT':
            return Response({'detail': 'Les étudiants ne peuvent pas proposer de thème directement.'}, status=403)

        allowed = ('ADMIN_ACADEMIC', 'SYSADMIN', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER')
        if role not in allowed:
            return Response({'detail': 'Non autorisé.'}, status=403)

        etudiant_id = request.data.get('etudiant_id')
        if not etudiant_id:
            return Response({'detail': 'etudiant_id est requis.'}, status=400)
        try:
            student = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        # Directeur ne peut proposer un thème qu'à son propre étudiant encadré
        if role in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            if not AffectationDirecteur.objects.filter(
                directeur=request.user, etudiant=student, statut='ACCEPTE'
            ).exists():
                return Response(
                    {'detail': 'Vous n\'êtes pas le directeur assigné à cet étudiant.'},
                    status=403,
                )

        serializer = ThemeSoutenanceSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        theme = serializer.save(etudiant=student)

        # Notifier l'étudiant
        proposeur = request.user.get_full_name() or request.user.username
        from accounts.models import Notification
        Notification.objects.create(
            destinataire=student.user,
            titre='Nouveau thème proposé 💡',
            message=(
                f'{proposeur} vous a proposé un thème : "{theme.titre}". '
                f'Consultez la page « Mes thèmes » pour le découvrir.'
            ),
            type_notif='THEME',
            lien='/etudiant/theme/nouveau',
        )

        return Response(ThemeSoutenanceSerializer(theme).data, status=201)


class ThemeMeView(APIView):
    """GET /api/themes/me/ — dernier thème de l'étudiant connecté."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)
        theme = ThemeSoutenance.objects.filter(etudiant=student).order_by('-date_soumission').first()
        if not theme:
            return Response({'detail': 'Aucun thème soumis.'}, status=404)
        return Response(ThemeSoutenanceSerializer(theme).data)


class VerifierThemeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, theme_id):
        if request.user.role not in ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'error': 'Non autorisé.'}, status=403)
        try:
            theme = ThemeSoutenance.objects.get(id=theme_id)
        except ThemeSoutenance.DoesNotExist:
            return Response({'error': 'Thème non trouvé'}, status=404)

        plagiat_ok  = request.data.get('verifie_plagiat', False)
        ia_ok       = request.data.get('verifie_ia', False)
        commentaire = request.data.get('commentaire', '')

        theme.verifie_plagiat          = plagiat_ok
        theme.verifie_ia               = ia_ok
        theme.date_verification        = timezone.now()
        theme.verifie_par              = request.user
        theme.commentaire_verification = commentaire
        theme.save()

        from documents.models import LogEntry
        LogEntry.objects.create(
            utilisateur=request.user, action='VALIDATE',
            objet_type='ThemeSoutenance', objet_id=theme.id,
            details={'verifie_plagiat': plagiat_ok, 'verifie_ia': ia_ok, 'commentaire': commentaire},
        )
        return Response({'message': 'Vérification effectuée', 'est_verifie': theme.est_verifie})


class EtudiantsListView(APIView):
    """GET /api/etudiants/ — liste tous les étudiants avec leur avancement."""
    permission_classes = [permissions.IsAuthenticated]

    _ALLOWED = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER')

    def get(self, request):
        if request.user.role not in self._ALLOWED:
            return Response({'detail': 'Non autorisé.'}, status=403)

        from documents.models import Document

        students = StudentProfile.objects.all().select_related('user', 'filiere').order_by('user__last_name')
        result = []
        for s in students:
            f = s.filiere_effective
            total_ue  = UniteEnseignement.objects.filter(filiere=f).count() if f else 0
            ue_val    = s.ue_validees.count()

            # Phase via serializer logic
            theme = ThemeSoutenance.objects.filter(etudiant=s).order_by('-date_soumission').first()
            if not theme:
                phase = 1
            elif theme.statut in ('PENDING', 'REJECTED'):
                phase = 2
            else:
                has_dir = AffectationDirecteur.objects.filter(etudiant=s, statut='ACCEPTE').exists()
                if not has_dir:
                    phase = 3
                else:
                    doc = Document.objects.filter(etudiant=s, type_document='memoire').order_by('-version').first()
                    if not doc:
                        phase = 4
                    elif doc.est_valide:
                        phase = 7
                    else:
                        phase = 6

            result.append({
                'id':             s.id,
                'nom':            s.user.last_name,
                'prenom':         s.user.first_name,
                'matricule':      s.matricule,
                'filiere_code':   f.code if f else s.filiere_choisie or '—',
                'filiere_nom':    f.nom  if f else s.get_filiere_choisie_display() or '—',
                'has_paid_fees':  s.has_paid_fees,
                'ue_validees':    ue_val,
                'total_ue':       total_ue,
                'phase':          phase,
                'theme_statut':   theme.statut if theme else None,
                'eligible':       s.is_eligible,
            })
        return Response(result)


# ══════════════════════════════════════════════════════════════════════════
# ESPACE ÉTUDIANT
# ══════════════════════════════════════════════════════════════════════════

class EtudiantProfileView(APIView):
    """GET /api/etudiant/profile/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)
        return Response(StudentProfileSerializer(student).data)


class EtudiantEligibiliteView(APIView):
    """GET /api/etudiant/eligibilite/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)

        theme_ok   = ThemeSoutenance.objects.filter(etudiant=student, statut='VALIDATED').exists()
        frais_ok   = student.has_paid_fees

        from documents.models import Document
        doc        = Document.objects.filter(etudiant=student, type_document='memoire').order_by('-version').first()
        memoire_ok = doc.est_valide if doc else False

        return Response({
            'eligible':       frais_ok and theme_ok and memoire_ok,
            'ue_validees':    student.ue_validees.exists(),
            'frais_payes':    frais_ok,
            'theme_valide':   theme_ok,
            'memoire_valide': memoire_ok,
            'message_bloquant': None if (frais_ok and theme_ok) else
                                'Frais non réglés ou thème non encore validé par la Direction.',
        })


class EtudiantMemoireView(APIView):
    """GET /api/etudiant/memoire/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)

        from documents.models import Document
        doc = Document.objects.filter(etudiant=student, type_document='memoire').order_by('-version').first()
        if not doc:
            return Response({'detail': 'Aucun mémoire déposé.'}, status=404)

        theme = ThemeSoutenance.objects.filter(etudiant=student).order_by('-date_soumission').first()
        statut = 'valide' if doc.est_valide else 'en_revision'

        affectation = AffectationDirecteur.objects.filter(
            etudiant=student, statut='ACCEPTE'
        ).select_related('directeur').first()
        directeur_nom = (
            affectation.directeur.get_full_name() or affectation.directeur.username
            if affectation else 'Non assigné'
        )

        try:
            fichier_url = request.build_absolute_uri(doc.fichier.url)
        except Exception:
            fichier_url = ''

        return Response({
            'id':          doc.id,
            'titre':       theme.titre if theme else 'Mémoire',
            'directeur':   directeur_nom,
            'niveau':      student.filiere.get_niveau_display() if student.filiere else 'Licence 3',
            'version':     f'v{doc.version}',
            'pages':       0,
            'pages_max':   120,
            'commentaire': doc.commentaire or '',
            'date_depot':  doc.date_upload.isoformat(),
            'statut':      statut,
            'fichier_url': fichier_url,
        })


class EtudiantMemoireVersionsView(APIView):
    """GET /api/etudiant/memoire/versions/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)

        from documents.models import Document
        docs = Document.objects.filter(etudiant=student, type_document='memoire').order_by('-version')

        result = []
        for doc in docs:
            try:
                taille = doc.fichier.size
            except Exception:
                taille = 0
            try:
                url = request.build_absolute_uri(doc.fichier.url)
            except Exception:
                url = ''
            result.append({
                'id': doc.id, 'version': doc.version,
                'date_upload': doc.date_upload.isoformat(),
                'taille': taille, 'url': url,
            })
        return Response(result)


class EtudiantMemoireUploadView(APIView):
    """POST /api/etudiant/memoire/upload/"""
    permission_classes = [permissions.IsAuthenticated]
    parser_classes     = [MultiPartParser, FormParser]

    def post(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Seuls les étudiants peuvent uploader.'}, status=403)

        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({'detail': 'Champ "fichier" manquant.'}, status=400)

        from documents.models import Document, LogEntry
        doc = Document.objects.create(
            etudiant=student, type_document='memoire', fichier=fichier,
        )
        LogEntry.objects.create(
            utilisateur=request.user, action='UPLOAD',
            objet_type='Document', objet_id=doc.id,
            details={'version': doc.version},
        )

        try:
            taille = doc.fichier.size
        except Exception:
            taille = 0
        try:
            url = request.build_absolute_uri(doc.fichier.url)
        except Exception:
            url = ''

        return Response({
            'id': doc.id, 'version': doc.version,
            'date_upload': doc.date_upload.isoformat(),
            'taille': taille, 'url': url,
        }, status=201)


class EtudiantSoutenanceView(APIView):
    """GET /api/etudiant/soutenance/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)
        try:
            from scheduling.models import Soutenance
            soutenance = Soutenance.objects.select_related(
                'salle', 'president', 'examinateur'
            ).filter(etudiant=student).order_by('-id').first()
            if not soutenance:
                return Response({'detail': 'Aucune soutenance planifiée.'}, status=404)
            return Response({
                'id':          soutenance.id,
                'date':        soutenance.date_soutenance.isoformat(),
                'salle':       soutenance.salle.nom if soutenance.salle else '—',
                'batiment':    '',
                'president':   soutenance.president.get_full_name() or soutenance.president.username,
                'examinateur': soutenance.examinateur.get_full_name() or soutenance.examinateur.username,
            })
        except Exception:
            return Response({'detail': 'Soutenance non disponible.'}, status=404)


# ══════════════════════════════════════════════════════════════════════════
# ANALYSE PLAGIAT / IA
# ══════════════════════════════════════════════════════════════════════════

# Rôles qui ont un accès global (direction + service examen)
_GLOBAL_ANALYSE_ROLES = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM')

def _peut_acceder_document(user, doc):
    """
    Retourne True si l'utilisateur est autorisé à voir/analyser ce document.

    - Direction académique & Service Examen : accès global.
    - Directeur de mémoire (INTERNAL/EXTERNAL_TRAINER) : uniquement les étudiants
      dont l'affectation est ACCEPTE et dont il est le directeur.
    - Examinateur / Président de jury (EXAMINER) : uniquement les étudiants dont
      il est l'examinateur ou président dans une Soutenance planifiée, OU dont il
      est l'examinateur assigné sur le ThemeSoutenance.
    """
    if user.role in _GLOBAL_ANALYSE_ROLES:
        return True

    etudiant = doc.etudiant  # StudentProfile

    if user.role in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
        return AffectationDirecteur.objects.filter(
            directeur=user,
            etudiant=etudiant,
            statut='ACCEPTE',
        ).exists()

    if user.role == 'EXAMINER':
        from scheduling.models import Soutenance
        from academic.models import ThemeSoutenance
        # Examinateur ou président dans une Soutenance
        if Soutenance.objects.filter(
            etudiant=etudiant,
        ).filter(
            models.Q(examinateur=user) | models.Q(president=user)
        ).exists():
            return True
        # Examinateur assigné sur le thème
        if ThemeSoutenance.objects.filter(
            etudiant=etudiant,
            examinateur_assigne=user,
        ).exists():
            return True

    return False


class AnalyserDocumentView(APIView):
    """
    POST /api/documents/<doc_id>/analyser/
    Accessible : DA, SE, Examinateur, Directeur de mémoire.
    Analyse le document pour plagiat et contenu IA.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, doc_id):
        if request.user.role not in _ANALYSE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)

        from documents.models import Document, LogEntry
        try:
            doc = Document.objects.get(id=doc_id)
        except Document.DoesNotExist:
            return Response({'detail': 'Document non trouvé.'}, status=404)

        if not _peut_acceder_document(request.user, doc):
            return Response(
                {'detail': 'Accès refusé. Vous n\'êtes ni le directeur ni l\'examinateur de cet étudiant.'},
                status=403,
            )

        # Extraction du texte (retourne maintenant un tuple)
        text, extraction_warning = extract_text(doc.fichier)
        if len(text.split()) < 50:
            detail = (
                extraction_warning
                or 'Document trop court ou illisible pour l\'analyse.'
            )
            return Response({'detail': detail}, status=400)

        # Analyse IA
        ia_result = analyse_ai(text)

        # Analyse plagiat : corpus = tous les autres mémoires
        other_docs = Document.objects.filter(type_document='memoire').exclude(id=doc_id)
        corpus = []
        for other in other_docs:
            try:
                other_text, _ = extract_text(other.fichier)
                if len(other_text.split()) < 30:
                    continue
                titre = f'Mémoire #{other.id}'
                theme = ThemeSoutenance.objects.filter(etudiant=other.etudiant).first()
                if theme:
                    titre = theme.titre
                corpus.append((other.id, titre, other_text))
            except Exception:
                continue

        plagiat_result = analyse_plagiat(text, corpus)

        # Journal
        LogEntry.objects.create(
            utilisateur=request.user,
            action='ANALYSE',
            objet_type='Document',
            objet_id=doc.id,
            details={
                'plagiat_score':      plagiat_result['score'],
                'ia_score':           ia_result['score'],
                'extraction_warning': extraction_warning,
            },
        )

        return Response({
            'document_id':        doc.id,
            'etudiant':           str(doc.etudiant) if doc.etudiant else '—',
            'version':            doc.version,
            'plagiat':            plagiat_result,
            'ia':                 ia_result,
            'extraction_warning': extraction_warning,
        })


class DecisionDocumentView(APIView):
    """
    POST /api/documents/<doc_id>/decision/
    Valide ou rejette un mémoire après analyse.
    Accessible : rôles _ANALYSE_ROLES.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, doc_id):
        if request.user.role not in _ANALYSE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)

        from documents.models import Document, LogEntry
        try:
            doc = Document.objects.get(id=doc_id)
        except Document.DoesNotExist:
            return Response({'detail': 'Document non trouvé.'}, status=404)

        if not _peut_acceder_document(request.user, doc):
            return Response(
                {'detail': "Accès refusé. Vous n'êtes ni le directeur ni l'examinateur de cet étudiant."},
                status=403,
            )

        action = request.data.get('action')  # 'valider' | 'rejeter'
        motif  = (request.data.get('motif') or '').strip()

        if action not in ('valider', 'rejeter'):
            return Response({'detail': 'action invalide (valider ou rejeter).'}, status=400)
        if action == 'rejeter' and not motif:
            return Response({'detail': 'Un motif est obligatoire pour le rejet.'}, status=400)

        decideur = request.user.get_full_name() or request.user.username

        if action == 'valider':
            doc.est_valide   = True
            doc.est_rejete   = False
            doc.motif_rejet  = None
            doc.save()
            notif_titre = 'Mémoire validé ✓'
            notif_msg   = (
                f'Votre mémoire (v{doc.version}) a été validé par {decideur} '
                f'suite à l\'analyse anti-plagiat et IA.'
            )
        else:
            doc.est_valide  = False
            doc.est_rejete  = True
            doc.motif_rejet = motif
            doc.save()
            notif_titre = 'Mémoire rejeté ✗'
            notif_msg   = (
                f'Votre mémoire (v{doc.version}) a été rejeté par {decideur}. '
                f'Motif : {motif}'
            )

        if doc.etudiant:
            from accounts.models import Notification
            Notification.objects.create(
                destinataire=doc.etudiant.user,
                titre=notif_titre,
                message=notif_msg,
                type_notif='ANNOTATION',
                lien='/etudiant/memoire/voir',
            )

        LogEntry.objects.create(
            utilisateur=request.user,
            action='VALIDER' if action == 'valider' else 'REJETER',
            objet_type='Document',
            objet_id=doc.id,
            details={'motif': motif, 'action': action},
        )

        statut_retour = 'valide' if doc.est_valide else ('rejete' if doc.est_rejete else 'en_attente')
        return Response({
            'document_id': doc.id,
            'statut': statut_retour,
            'message': notif_msg,
        })


class HistoriqueDocumentView(APIView):
    """
    GET /api/documents/<doc_id>/historique/
    Trace complète des actions effectuées sur un document (dépôt, analyse,
    validation, rejet). Garantit l'accès permanent aux traces de décision,
    y compris pour l'étudiant propriétaire du document.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, doc_id):
        from documents.models import Document, LogEntry
        try:
            doc = Document.objects.get(id=doc_id)
        except Document.DoesNotExist:
            return Response({'detail': 'Document non trouvé.'}, status=404)

        est_proprietaire = bool(doc.etudiant and doc.etudiant.user_id == request.user.id)
        if not est_proprietaire and not _peut_acceder_document(request.user, doc):
            return Response({'detail': 'Accès refusé.'}, status=403)

        logs = LogEntry.objects.filter(
            objet_type='Document', objet_id=doc.id
        ).select_related('utilisateur').order_by('-date_heure')

        data = [
            {
                'id':           log.id,
                'utilisateur':  (log.utilisateur.get_full_name() or log.utilisateur.username) if log.utilisateur else 'Système',
                'action':       log.action,
                'action_label': log.get_action_display(),
                'details':      log.details,
                'date':         log.date_heure.isoformat(),
            }
            for log in logs
        ]
        return Response(data)


class ListeDocumentsAnalysableView(APIView):
    """
    GET /api/documents/analysables/
    Retourne tous les mémoires soumis (pour les rôles autorisés).
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in _ANALYSE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)

        from documents.models import Document
        all_docs = Document.objects.filter(type_document='memoire').order_by('-date_upload')

        # Direction & service examen: accès global. Directeurs et examinateurs: uniquement leurs étudiants.
        if request.user.role in _GLOBAL_ANALYSE_ROLES:
            docs = all_docs
        else:
            docs = [doc for doc in all_docs if _peut_acceder_document(request.user, doc)]

        result = []
        for doc in docs:
            theme = ThemeSoutenance.objects.filter(etudiant=doc.etudiant).order_by('-date_soumission').first()
            try:
                taille = doc.fichier.size
            except Exception:
                taille = 0
            try:
                url = request.build_absolute_uri(doc.fichier.url)
            except Exception:
                url = None
            result.append({
                'id':          doc.id,
                'version':     doc.version,
                'date_upload': doc.date_upload.isoformat(),
                'taille':      taille,
                'titre':       theme.titre if theme else f'Mémoire #{doc.id}',
                'etudiant':    str(doc.etudiant.user.get_full_name()) if doc.etudiant else '—',
                'statut':      'valide' if doc.est_valide else ('rejete' if doc.est_rejete else 'en_attente'),
                'url':         url,
            })
        return Response(result)


# ══════════════════════════════════════════════════════════════════════════
# THÈME — PATCH / DOSSIERS EXAMEN
# ══════════════════════════════════════════════════════════════════════════

class ThemeDetailUpdateView(APIView):
    """PATCH /api/themes/<pk>/ — Direction ou Service Examen met à jour le statut d'un thème."""
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        _ALLOWED = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER')
        if request.user.role not in _ALLOWED:
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            theme = ThemeSoutenance.objects.get(id=pk)
        except ThemeSoutenance.DoesNotExist:
            return Response({'detail': 'Thème non trouvé.'}, status=404)

        # Directeur ne peut modifier que les thèmes de ses propres étudiants
        if request.user.role in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            if not AffectationDirecteur.objects.filter(
                directeur=request.user, etudiant=theme.etudiant, statut='ACCEPTE'
            ).exists():
                return Response({'detail': 'Non autorisé — thème non assigné.'}, status=403)

        nouveau_statut = request.data.get('statut')
        remarques = request.data.get('remarques_examinateur')

        statut_valides = [c[0] for c in ThemeSoutenance.STATUS_CHOICES]
        if nouveau_statut and nouveau_statut in statut_valides:
            theme.statut = nouveau_statut
        if remarques is not None:
            theme.remarques_examinateur = remarques
        theme.save()

        from accounts.models import Notification
        affectation = AffectationDirecteur.objects.filter(
            etudiant=theme.etudiant, statut='ACCEPTE'
        ).first()

        if nouveau_statut == 'VALIDATED':
            from documents.models import Document as DocModel
            a_memoire = DocModel.objects.filter(
                etudiant=theme.etudiant, type_document='memoire'
            ).exists()

            if a_memoire:
                # Contexte : validation du dossier de soutenance complet
                Notification.objects.create(
                    destinataire=theme.etudiant.user,
                    titre='Dossier validé — Éligible à la soutenance',
                    message=(
                        f'Votre dossier pour le thème "{theme.titre}" a été validé par le Service Examen. '
                        'Toutes les conditions sont remplies (UE, frais, vérification IA). '
                        'Vous êtes éligible à la soutenance — la planification va débuter.'
                    ),
                    type_notif='THEME',
                    lien='/etudiant/soutenance',
                )
                if affectation:
                    Notification.objects.create(
                        destinataire=affectation.directeur,
                        titre=f"Dossier validé — {theme.etudiant.user.get_full_name()}",
                        message=(
                            f'Le dossier de votre étudiant pour le thème "{theme.titre}" est conforme. '
                            'La soutenance peut être planifiée.'
                        ),
                        type_notif='THEME',
                        lien='/directeur/suivi',
                    )
            else:
                # Contexte : première validation de thème (avant dépôt mémoire)
                Notification.objects.create(
                    destinataire=theme.etudiant.user,
                    titre='Thème validé',
                    message=f'Votre thème "{theme.titre}" a été validé. Vous pouvez déposer votre mémoire.',
                    type_notif='THEME',
                    lien='/etudiant/memoire',
                )
                if affectation:
                    Notification.objects.create(
                        destinataire=affectation.directeur,
                        titre=f"Thème validé — {theme.etudiant.user.get_full_name()}",
                        message=f'Vous avez validé le thème "{theme.titre}". Votre étudiant peut maintenant déposer son mémoire.',
                        type_notif='THEME',
                        lien='/directeur/suivi',
                    )

        elif nouveau_statut == 'REJECTED':
            Notification.objects.create(
                destinataire=theme.etudiant.user,
                titre='Thème rejeté — correction requise',
                message=(
                    f'Votre thème "{theme.titre}" nécessite des corrections. '
                    f'{remarques or ""} Discutez avec votre directeur.'
                ),
                type_notif='THEME',
                lien='/etudiant/theme/nouveau',
            )
            if affectation:
                Notification.objects.create(
                    destinataire=affectation.directeur,
                    titre=f"Thème rejeté — {theme.etudiant.user.get_full_name()}",
                    message=(
                        f'Le thème "{theme.titre}" a été rejeté. '
                        f'Proposez un nouveau sujet à votre étudiant via le chat.'
                    ),
                    type_notif='THEME',
                    lien=f'/chat/{affectation.id}' if affectation else '/directeur/suivi',
                )

        elif nouveau_statut == 'BLOCKED':
            # Calcul automatique des problèmes détectés
            etudiant = theme.etudiant
            problemes = []
            f_eff = etudiant.filiere_effective
            ue_total    = UniteEnseignement.objects.filter(filiere=f_eff).count() if f_eff else 0
            ue_validees = etudiant.ue_validees.count()
            if ue_total > 0 and ue_validees < ue_total:
                problemes.append(f"UE incomplètes ({ue_validees}/{ue_total} validées)")
            if not etudiant.has_paid_fees:
                problemes.append("Frais de soutenance non réglés")

            # Motif fourni manuellement par le SE (peut compléter la liste auto)
            if remarques:
                problemes.append(remarques)

            liste_pb = " ; ".join(problemes) if problemes else (remarques or "Non-conformité détectée")

            Notification.objects.create(
                destinataire=theme.etudiant.user,
                titre='Dossier bloqué — régularisation requise',
                message=(
                    f'Votre dossier "{theme.titre}" a été bloqué par le Service Examen. '
                    f'Motif(s) : {liste_pb}. '
                    'Veuillez régulariser votre situation (paiement, UE manquantes, correction du mémoire) '
                    'puis contactez le Service Examen pour réactivation.'
                ),
                type_notif='THEME',
                lien='/etudiant/dossier',
            )
            if affectation:
                Notification.objects.create(
                    destinataire=affectation.directeur,
                    titre=f"Dossier bloqué — {theme.etudiant.user.get_full_name()}",
                    message=(
                        f'Le dossier de votre étudiant ({theme.titre}) a été bloqué. '
                        f'Problème(s) : {liste_pb}. Accompagnez-le dans la régularisation.'
                    ),
                    type_notif='THEME',
                    lien='/directeur/suivi',
                )

        return Response(ThemeSoutenanceSerializer(theme).data)


class ThemeDossiersExamenView(APIView):
    """GET /api/themes/dossiers_examen/ — Vue combinée thème+étudiant+éligibilité pour le Service Examen."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        from documents.models import Document

        themes = ThemeSoutenance.objects.select_related(
            'etudiant__user', 'etudiant__filiere', 'examinateur_assigne'
        ).all().order_by('-date_soumission')

        result = []
        for theme in themes:
            etudiant = theme.etudiant
            f_eff = etudiant.filiere_effective
            ue_total = UniteEnseignement.objects.filter(filiere=f_eff).count() if f_eff else 0
            ue_validees = etudiant.ue_validees.count()

            filiere_display = (
                etudiant.get_filiere_choisie_display() if etudiant.filiere_choisie
                else (f_eff.code if f_eff else '—')
            )
            niveau = f_eff.get_niveau_display() if f_eff else 'Licence'

            if theme.verifie_ia:
                anti_ia = 'VALIDE'
            elif theme.verifie_plagiat:
                anti_ia = 'EN_COURS'
            else:
                anti_ia = None

            # Dernier document mémoire déposé
            last_doc = Document.objects.filter(
                etudiant=etudiant, type_document='memoire'
            ).order_by('-version').first()

            doc_nom = None
            doc_url = None
            doc_version = None
            if last_doc and last_doc.fichier:
                try:
                    doc_url = request.build_absolute_uri(last_doc.fichier.url)
                    doc_nom = last_doc.fichier.name.split('/')[-1]
                    doc_version = last_doc.version
                except Exception:
                    pass

            result.append({
                'id':                     theme.id,
                'etudiant_id':            etudiant.id,
                'etudiant_nom':           f"{etudiant.user.first_name} {etudiant.user.last_name}".strip() or etudiant.user.username,
                'matricule':              etudiant.matricule,
                'filiere':                filiere_display,
                'niveau':                 niveau,
                'titre_memoire':          theme.titre,
                'statut':                 theme.statut,
                'ue':                     f"{ue_validees}/{ue_total}",
                'ue_validees':            ue_validees,
                'total_ue':               ue_total,
                'paiement':               'PAYE' if etudiant.has_paid_fees else 'NON_PAYE',
                'anti_ia':                anti_ia,
                'score_plagiat':          0,
                'verifie_plagiat':        theme.verifie_plagiat,
                'verifie_ia':             theme.verifie_ia,
                'examinateur_assigne_id':  theme.examinateur_assigne_id,
                'examinateur_assigne_nom': (
                    theme.examinateur_assigne.get_full_name()
                    if theme.examinateur_assigne else None
                ),
                'document_nom':           doc_nom,
                'document_url':           doc_url,
                'document_version':       doc_version,
            })
        return Response(result)


# ══════════════════════════════════════════════════════════════════════════
# ASSIGNER EXAMINATEUR AU THÈME
# ══════════════════════════════════════════════════════════════════════════

class AssignerExaminateurView(APIView):
    """
    PATCH /api/themes/<pk>/assigner-examinateur/
    Service Examen ou Direction Académique assigne un examinateur à un thème.
    """
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        if request.user.role not in ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            theme = ThemeSoutenance.objects.select_related('etudiant__user').get(pk=pk)
        except ThemeSoutenance.DoesNotExist:
            return Response({'detail': 'Thème introuvable.'}, status=404)

        examinateur_id = request.data.get('examinateur_id')
        if not examinateur_id:
            return Response({'detail': 'examinateur_id est requis.'}, status=400)

        from accounts.models import User as AccountUser, Notification
        try:
            examinateur = AccountUser.objects.get(
                pk=examinateur_id,
                role__in=('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'EXAMINER'),
            )
        except AccountUser.DoesNotExist:
            return Response({'detail': 'Examinateur introuvable.'}, status=404)

        theme.examinateur_assigne = examinateur
        theme.save(update_fields=['examinateur_assigne'])

        etudiant_nom = theme.etudiant.user.get_full_name() or theme.etudiant.user.username
        Notification.objects.create(
            destinataire=examinateur,
            titre=f'[Assignation] Examinateur — {etudiant_nom}',
            message=(
                f"Vous avez été désigné comme examinateur pour le mémoire de {etudiant_nom} "
                f"({theme.titre[:60]}). Veuillez procéder à l'analyse du document."
            ),
            type_notif='AFFECTATION',
            lien='/analyse',
        )

        return Response({
            'detail': f'{examinateur.get_full_name()} assigné comme examinateur.',
            'examinateur_assigne_id':  examinateur.id,
            'examinateur_assigne_nom': examinateur.get_full_name(),
        })


# ══════════════════════════════════════════════════════════════════════════
# DIRECTEURS AVEC LEURS ÉTUDIANTS — Service Examen / Direction
# ══════════════════════════════════════════════════════════════════════════

class DirecteursAvecEtudiantsView(APIView):
    """
    GET /api/directeurs/avec-etudiants/
    Liste tous les directeurs de mémoire ayant au moins un étudiant affecté (ACCEPTE),
    avec la liste de leurs étudiants.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN', 'CHARGE_ORGANISATION'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        affectations = AffectationDirecteur.objects.filter(
            statut='ACCEPTE'
        ).select_related('etudiant__user', 'directeur').order_by(
            'directeur__last_name', 'directeur__first_name'
        )

        directeurs_map: dict = {}
        for aff in affectations:
            dir_id = aff.directeur.id
            if dir_id not in directeurs_map:
                directeurs_map[dir_id] = {
                    'id':       dir_id,
                    'nom':      aff.directeur.last_name,
                    'prenom':   aff.directeur.first_name,
                    'email':    aff.directeur.email,
                    'role':     aff.directeur.role,
                    'etudiants': [],
                }
            directeurs_map[dir_id]['etudiants'].append({
                'id':             aff.etudiant.id,
                'affectation_id': aff.id,
                'nom':            aff.etudiant.user.last_name,
                'prenom':         aff.etudiant.user.first_name,
                'matricule':      aff.etudiant.matricule,
            })

        return Response(list(directeurs_map.values()))


# ══════════════════════════════════════════════════════════════════════════
# DIRECTEUR DE MÉMOIRE — MES ÉTUDIANTS
# ══════════════════════════════════════════════════════════════════════════

class DirecteurMesEtudiantsView(APIView):
    """GET /api/etudiants/directeur/mes-etudiants/ — Directeur voit ses étudiants encadrés (via AffectationDirecteur)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        from documents.models import Document

        affectations = AffectationDirecteur.objects.filter(
            directeur=request.user, statut='ACCEPTE'
        ).select_related('etudiant__user', 'etudiant__filiere')

        result = []
        for aff in affectations:
            etudiant = aff.etudiant
            theme = ThemeSoutenance.objects.filter(
                etudiant=etudiant
            ).order_by('-date_soumission').first()
            last_doc = Document.objects.filter(
                etudiant=etudiant, type_document='memoire'
            ).order_by('-version').first()

            f_eff2 = etudiant.filiere_effective
            filiere_display = (
                etudiant.get_filiere_choisie_display() if etudiant.filiere_choisie
                else (f_eff2.code if f_eff2 else '—')
            )

            memoire_url = None
            if last_doc and last_doc.fichier:
                try:
                    memoire_url = request.build_absolute_uri(last_doc.fichier.url)
                except Exception:
                    pass

            result.append({
                'id':              etudiant.id,
                'affectation_id':  aff.id,
                'nom':             etudiant.user.last_name,
                'prenom':          etudiant.user.first_name,
                'matricule':       etudiant.matricule,
                'filiere':         filiere_display,
                'theme_id':        theme.id if theme else None,
                'theme_titre':     theme.titre if theme else '—',
                'theme_statut':    theme.statut if theme else None,
                'memoire_depose':  last_doc is not None,
                'memoire_version': f"v{last_doc.version}" if last_doc else None,
                'memoire_doc_id':  last_doc.id if last_doc else None,
                'memoire_url':     memoire_url,
            })
        return Response(result)


# ══════════════════════════════════════════════════════════════════════════
# FILIÈRES / UE
# ══════════════════════════════════════════════════════════════════════════

class FiliereListView(APIView):
    """GET /api/filieres/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(FiliereSerializer(Filiere.objects.all(), many=True).data)


class UEParFiliereView(APIView):
    """GET /api/filieres/<filiere_id>/ue/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, filiere_id):
        try:
            filiere = Filiere.objects.get(id=filiere_id)
        except Filiere.DoesNotExist:
            return Response({'detail': 'Filière introuvable.'}, status=404)
        ues = UniteEnseignement.objects.filter(filiere=filiere)
        return Response(UniteEnseignementSerializer(ues, many=True).data)


class UEManquantesView(APIView):
    """GET /api/etudiants/<etudiant_id>/ue-manquantes/"""
    permission_classes = [permissions.IsAuthenticated]

    _ALLOWED = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER')

    def get(self, request, etudiant_id):
        if request.user.role not in self._ALLOWED and not (
            request.user.role == 'STUDENT' and
            StudentProfile.objects.filter(id=etudiant_id, user=request.user).exists()
        ):
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        filiere = etudiant.filiere_effective
        if not filiere:
            return Response({'detail': 'Filière non assignée.'}, status=400)

        toutes_ues = UniteEnseignement.objects.filter(filiere=filiere)
        validees_ids = etudiant.ue_validees.values_list('id', flat=True)
        manquantes = toutes_ues.exclude(id__in=validees_ids)
        return Response({
            'etudiant': str(etudiant),
            'filiere':  filiere.code,
            'total_ue': toutes_ues.count(),
            'validees': etudiant.ue_validees.count(),
            'manquantes': UniteEnseignementSerializer(manquantes, many=True).data,
        })


# ══════════════════════════════════════════════════════════════════════════
# NOTES UE
# ══════════════════════════════════════════════════════════════════════════

class NoteEtudiantListView(APIView):
    """GET /api/etudiants/<etudiant_id>/notes/  |  POST (CHEF_SERVICE_EXAM)"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, etudiant_id):
        _ALLOWED = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER')
        if request.user.role not in _ALLOWED and not (
            request.user.role == 'STUDENT' and
            StudentProfile.objects.filter(id=etudiant_id, user=request.user).exists()
        ):
            return Response({'detail': 'Non autorisé.'}, status=403)

        notes = NoteEtudiant.objects.filter(etudiant_id=etudiant_id).select_related('ue')
        return Response(NoteEtudiantSerializer(notes, many=True).data)

    def post(self, request, etudiant_id):
        if request.user.role not in ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        serializer = NoteEtudiantSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        note = serializer.save(etudiant=etudiant)

        # Auto-add to ue_validees if validated
        if note.statut == 'VALIDE':
            etudiant.ue_validees.add(note.ue)

        return Response(NoteEtudiantSerializer(note).data, status=201)


# ══════════════════════════════════════════════════════════════════════════
# AFFECTATION DIRECTEUR
# ══════════════════════════════════════════════════════════════════════════

# Règle de visibilité des enseignants par filière étudiant :
#
#  filiere_principale='GL'  → regroupe les profs GL + Dév. Web
#  filiere_principale='RSS' → regroupe les profs RSS + Cybersécurité
#  filiere_principale='WDIG'→ profs spécifiques WDIG
#
#  GL   → voit groupe GL  (GL/DWM)
#  DWM  → voit groupe GL  (GL/DWM, même groupe)
#  WDIG → voit groupe GL  + groupe WDIG  (ils peuvent choisir parmi GL/DWM ET WDIG)
#  RSS  → voit groupe RSS (RSS/CS)
#  CS   → voit groupe RSS (RSS/CS, même groupe)
_FILIERES_VISIBLES: dict[str, list[str]] = {
    'GL':   ['GL'],
    'DWM':  ['GL'],
    'WDIG': ['GL', 'WDIG'],
    'RSS':  ['RSS'],
    'CS':   ['RSS'],
}


class DirecteursDisponiblesView(APIView):
    """
    GET /api/directeurs/
    - STUDENT : retourne uniquement les enseignants de sa filière (+ filières associées).
    - Autres rôles : retourne tous les enseignants (aucun filtre filière).
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from accounts.models import User
        qs = User.objects.filter(
            role__in=['INTERNAL_TRAINER', 'EXTERNAL_TRAINER']
        ).order_by('last_name', 'first_name')

        # Filtrage filière pour les étudiants
        if request.user.role == 'STUDENT':
            student = get_student_or_none(request.user)
            if student and student.filiere_choisie:
                filieres_autorisees = _FILIERES_VISIBLES.get(
                    student.filiere_choisie, [student.filiere_choisie]
                )
                # N'inclure que les enseignants dont la filière est dans la liste autorisée
                # Les enseignants sans filière_principale ne sont PAS inclus
                qs = qs.filter(filiere_principale__in=filieres_autorisees)

        _FILIERE_LABELS = {
            'GL':   'GL & Dév. Web',
            'RSS':  'RSS & Cybersécurité',
            'WDIG': 'Web Design',
        }
        result = []
        for d in qs:
            result.append({
                'id':                d.id,
                'nom':               d.last_name,
                'prenom':            d.first_name,
                'email':             d.email,
                'role':              d.role,
                'is_internal':       d.is_internal,
                'charge_travail':    d.get_charge_travail(),
                'niveau_pro':        d.niveau_professionnel or '',
                'filiere_principale': _FILIERE_LABELS.get(d.filiere_principale or '', d.filiere_principale or ''),
            })
        return Response(result)


class AffectationListCreateView(APIView):
    """
    GET  — ADMIN_ACADEMIC: toutes | STUDENT: les siennes | DIRECTEUR: demandes qui le concernent
    POST — STUDENT: créer une demande
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        role = request.user.role
        if role in ('ADMIN_ACADEMIC', 'SYSADMIN'):
            qs = AffectationDirecteur.objects.select_related(
                'etudiant__user', 'directeur', 'decide_par'
            ).all()
        elif role == 'STUDENT':
            student = get_student_or_none(request.user)
            if not student:
                return Response([], status=200)
            qs = AffectationDirecteur.objects.filter(etudiant=student)
        elif role in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            qs = AffectationDirecteur.objects.filter(directeur=request.user)
        else:
            return Response({'detail': 'Non autorisé.'}, status=403)
        return Response(AffectationDirecteurSerializer(qs, many=True).data)

    def post(self, request):
        student = get_student_or_none(request.user)
        if not student:
            return Response({'detail': 'Seuls les étudiants peuvent faire une demande.'}, status=403)

        # One pending affectation at a time
        if AffectationDirecteur.objects.filter(etudiant=student, statut='EN_ATTENTE').exists():
            return Response(
                {'detail': 'Vous avez déjà une demande en attente.'},
                status=400,
            )

        serializer = AffectationDirecteurSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        affectation = serializer.save(etudiant=student)

        # Notifier la direction et le directeur demandé
        from accounts.models import Notification, User as AccountUser
        etudiant_nom = request.user.get_full_name() or request.user.username
        directeur_nom = affectation.directeur.get_full_name() or affectation.directeur.username

        for admin in AccountUser.objects.filter(role__in=['ADMIN_ACADEMIC', 'SYSADMIN']):
            Notification.objects.create(
                destinataire=admin,
                titre='Nouvelle demande de directeur',
                message=f'{etudiant_nom} a demandé {directeur_nom} comme directeur de mémoire.',
                type_notif='AFFECTATION',
                lien='/direction/affectations',
            )

        # Notifier le directeur demandé directement
        Notification.objects.create(
            destinataire=affectation.directeur,
            titre=f'Demande de direction — {etudiant_nom}',
            message=(
                f"{etudiant_nom} vous a choisi comme directeur de mémoire. "
                f"La demande est en attente de validation par la direction académique."
            ),
            type_notif='AFFECTATION',
            lien='/directeur/suivi-memoire',
        )

        return Response(AffectationDirecteurSerializer(affectation).data, status=201)


class AffectationDetailView(APIView):
    """
    GET    /api/affectations/<pk>/
    PATCH  /api/affectations/<pk>/  — ADMIN_ACADEMIC: accepter/refuser
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_obj(self, pk):
        try:
            return AffectationDirecteur.objects.get(pk=pk)
        except AffectationDirecteur.DoesNotExist:
            return None

    def get(self, request, pk):
        obj = self._get_obj(pk)
        if not obj:
            return Response({'detail': 'Introuvable.'}, status=404)
        return Response(AffectationDirecteurSerializer(obj).data)

    def patch(self, request, pk):
        if request.user.role not in ('ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        obj = self._get_obj(pk)
        if not obj:
            return Response({'detail': 'Introuvable.'}, status=404)

        from accounts.models import Notification
        action = request.data.get('statut')

        # ── Réattribution directe ──────────────────────────────────────────
        if action == 'REATTRIBUER':
            nouveau_dir_id = request.data.get('nouveau_directeur')
            motif          = request.data.get('motif_reattribution', '').strip()
            if not nouveau_dir_id:
                return Response({'detail': 'nouveau_directeur est requis.'}, status=400)
            if not motif:
                return Response({'detail': 'motif_reattribution est requis.'}, status=400)
            from accounts.models import User as AccountUser
            try:
                nouveau_dir = AccountUser.objects.get(
                    id=nouveau_dir_id,
                    role__in=('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'),
                )
            except AccountUser.DoesNotExist:
                return Response({'detail': 'Directeur introuvable.'}, status=404)

            ancien_dir = obj.directeur
            obj.directeur           = nouveau_dir
            obj.statut              = 'ACCEPTE'
            obj.decide_par          = request.user
            obj.date_decision       = tz.now()
            obj.motif_reattribution = motif
            obj.save()

            etudiant_nom    = obj.etudiant.user.get_full_name() or obj.etudiant.user.username
            nouveau_dir_nom = nouveau_dir.get_full_name() or nouveau_dir.username
            ancien_dir_nom  = ancien_dir.get_full_name() or ancien_dir.username

            # Notifier l'étudiant
            Notification.objects.create(
                destinataire=obj.etudiant.user,
                titre='Directeur de mémoire réattribué',
                message=(
                    f"La direction académique vous a attribué un nouveau directeur de mémoire.\n\n"
                    f"Nouveau directeur : {nouveau_dir_nom}\n"
                    f"Motif de réattribution : {motif}\n\n"
                    f"Vous pouvez maintenant le contacter via le chat."
                ),
                type_notif='AFFECTATION',
                lien=f'/chat/{obj.id}',
            )
            # Notifier le nouveau directeur
            Notification.objects.create(
                destinataire=nouveau_dir,
                titre=f'Nouvelle affectation — {etudiant_nom}',
                message=(
                    f"La direction académique vous a affecté l'étudiant {etudiant_nom} "
                    f"comme directeur de mémoire.\n\nMotif de réattribution : {motif}"
                ),
                type_notif='AFFECTATION',
                lien='/directeur/suivi',
            )
            return Response(AffectationDirecteurSerializer(obj).data)

        # ── Accepter / (Refuser gardé pour compatibilité) ──────────────────
        if action not in ('ACCEPTE', 'REFUSE'):
            return Response({'detail': "statut invalide. Valeurs : ACCEPTE, REFUSE, REATTRIBUER."}, status=400)

        obj.statut        = action
        obj.decide_par    = request.user
        obj.date_decision = tz.now()
        if action == 'REFUSE':
            obj.motif_refus = request.data.get('motif_refus', '')
        obj.save()

        directeur_nom = obj.directeur.get_full_name() or obj.directeur.username
        if action == 'ACCEPTE':
            Notification.objects.create(
                destinataire=obj.etudiant.user,
                titre='Directeur affecté ✓',
                message=f'{directeur_nom} a été validé comme votre directeur de mémoire. Vous pouvez maintenant le contacter via le chat.',
                type_notif='AFFECTATION',
                lien=f'/chat/{obj.id}',
            )
            Notification.objects.create(
                destinataire=obj.directeur,
                titre='Nouvelle affectation',
                message=f'{obj.etudiant.user.get_full_name() or obj.etudiant.user.username} vous a été affecté comme directeur de mémoire.',
                type_notif='AFFECTATION',
                lien='/directeur/suivi',
            )
        else:
            motif = obj.motif_refus or ''
            Notification.objects.create(
                destinataire=obj.etudiant.user,
                titre='Demande de directeur refusée',
                message=f'Votre demande pour {directeur_nom} a été refusée.{(" Motif : " + motif) if motif else " Veuillez choisir un autre directeur."}',
                type_notif='AFFECTATION',
                lien='/etudiant/choisir-directeur',
            )

        return Response(AffectationDirecteurSerializer(obj).data)


# ══════════════════════════════════════════════════════════════════════════
# RATTRAPAGES
# ══════════════════════════════════════════════════════════════════════════

class RattrapageListCreateView(APIView):
    """
    GET  — CHEF_SERVICE_EXAM/ADMIN: tous | STUDENT: les siens | SERVICE_RECOUVREMENT: tous
    POST — CHEF_SERVICE_EXAM: créer
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        role = request.user.role
        if role in ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN', 'SERVICE_RECOUVREMENT'):
            qs = Rattrapage.objects.select_related('etudiant__user', 'ue').all()
        elif role == 'STUDENT':
            student = get_student_or_none(request.user)
            if not student:
                return Response([], status=200)
            qs = Rattrapage.objects.filter(etudiant=student)
        else:
            return Response({'detail': 'Non autorisé.'}, status=403)
        return Response(RattrapageSerializer(qs, many=True).data)

    def post(self, request):
        if request.user.role != 'CHEF_SERVICE_EXAM':
            return Response({'detail': 'Non autorisé.'}, status=403)
        serializer = RattrapageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        rattrapage = serializer.save(cree_par=request.user)
        return Response(RattrapageSerializer(rattrapage).data, status=201)


class RattrapageDetailView(APIView):
    """PATCH /api/rattrapages/<pk>/ — mise à jour partielle selon le rôle."""
    permission_classes = [permissions.IsAuthenticated]

    def _get(self, pk):
        try:
            return Rattrapage.objects.get(pk=pk)
        except Rattrapage.DoesNotExist:
            return None

    def get(self, request, pk):
        obj = self._get(pk)
        if not obj:
            return Response({'detail': 'Introuvable.'}, status=404)
        return Response(RattrapageSerializer(obj).data)

    def patch(self, request, pk):
        obj = self._get(pk)
        if not obj:
            return Response({'detail': 'Introuvable.'}, status=404)
        role = request.user.role

        if role == 'CHEF_SERVICE_EXAM':
            allowed_fields = {'date', 'salle', 'frais', 'statut', 'note_obtenue'}
        elif role == 'SERVICE_RECOUVREMENT':
            allowed_fields = {'valide_par_recouvrement'}
        elif role in ('ADMIN_ACADEMIC', 'SYSADMIN'):
            allowed_fields = set(RattrapageSerializer.Meta.fields) - {'id', 'date_creation'}
        else:
            return Response({'detail': 'Non autorisé.'}, status=403)

        data = {k: v for k, v in request.data.items() if k in allowed_fields}
        serializer = RattrapageSerializer(obj, data=data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        serializer.save()
        return Response(serializer.data)


class RattraapageSoumettreView(APIView):
    """POST /api/rattrapages/<pk>/soumettre-paiement/ — étudiant soumet sa preuve."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        if request.user.role != 'STUDENT':
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            obj = Rattrapage.objects.get(pk=pk)
        except Rattrapage.DoesNotExist:
            return Response({'detail': 'Introuvable.'}, status=404)

        if obj.etudiant.user != request.user:
            return Response({'detail': 'Non autorisé.'}, status=403)

        preuve = request.FILES.get('preuve_paiement')
        if not preuve:
            return Response({'detail': 'Fichier preuve_paiement manquant.'}, status=400)

        obj.preuve_paiement = preuve
        obj.statut = 'PAIEMENT_SOUMIS'
        obj.save()
        return Response(RattrapageSerializer(obj).data)


class RattrapageAutorisationView(APIView):
    """POST /api/rattrapages/<pk>/autoriser/ — CHEF_SERVICE_EXAM autorise."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        if request.user.role != 'CHEF_SERVICE_EXAM':
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            obj = Rattrapage.objects.get(pk=pk)
        except Rattrapage.DoesNotExist:
            return Response({'detail': 'Introuvable.'}, status=404)

        obj.statut = 'AUTORISE'
        obj.save()
        return Response(RattrapageSerializer(obj).data)


class RattrapageValiderPaiementView(APIView):
    """POST /api/rattrapages/<pk>/valider-paiement/ — SERVICE_RECOUVREMENT valide le paiement."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        if request.user.role != 'SERVICE_RECOUVREMENT':
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            obj = Rattrapage.objects.get(pk=pk)
        except Rattrapage.DoesNotExist:
            return Response({'detail': 'Introuvable.'}, status=404)

        obj.valide_par_recouvrement = True
        obj.save()
        return Response(RattrapageSerializer(obj).data)


# ══════════════════════════════════════════════════════════════════════════
# AUTORISATION SOUTENANCE
# ══════════════════════════════════════════════════════════════════════════

class SoutenanceAutorisationView(APIView):
    """GET /api/soutenance/verifier-autorisation/<etudiant_id>/"""
    permission_classes = [permissions.IsAuthenticated]

    _ALLOWED = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHEF_SERVICE_EXAM', 'SERVICE_RECOUVREMENT')

    def get(self, request, etudiant_id):
        if request.user.role not in self._ALLOWED and not (
            request.user.role == 'STUDENT' and
            StudentProfile.objects.filter(id=etudiant_id, user=request.user).exists()
        ):
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        # Check frais
        frais_ok = etudiant.has_paid_fees

        # Check UE
        f_sout = etudiant.filiere_effective
        total_ue = UniteEnseignement.objects.filter(filiere=f_sout).count() if f_sout else 0
        ue_validees = etudiant.ue_validees.count()
        ue_ok = (ue_validees >= total_ue) and total_ue > 0

        # Check theme
        theme_ok = ThemeSoutenance.objects.filter(etudiant=etudiant, statut='VALIDATED').exists()

        # Check memoire
        from documents.models import Document
        doc = Document.objects.filter(etudiant=etudiant, type_document='memoire', est_valide=True).exists()

        # Check affectation directeur
        affectation_ok = AffectationDirecteur.objects.filter(
            etudiant=etudiant, statut='ACCEPTE'
        ).exists()

        eligible = all([frais_ok, ue_ok, theme_ok, doc, affectation_ok])

        return Response({
            'etudiant':         str(etudiant),
            'eligible':         eligible,
            'frais_payes':      frais_ok,
            'ue_validees':      f"{ue_validees}/{total_ue}",
            'ue_ok':            ue_ok,
            'theme_valide':     theme_ok,
            'memoire_valide':   doc,
            'directeur_assigne': affectation_ok,
        })


# ══════════════════════════════════════════════════════════════════════════
# MESSAGERIE
# ══════════════════════════════════════════════════════════════════════════

def _check_participant(affectation_pk, user):
    """Retourne (affectation, error_response). Vérifie que user est étudiant ou directeur de cette affectation."""
    try:
        aff = AffectationDirecteur.objects.get(pk=affectation_pk)
    except AffectationDirecteur.DoesNotExist:
        return None, Response({'detail': 'Affectation introuvable.'}, status=404)
    is_student   = (user.role == 'STUDENT' and aff.etudiant.user == user)
    is_directeur = (user == aff.directeur)
    if not (is_student or is_directeur):
        return None, Response({'detail': 'Non autorisé.'}, status=403)
    return aff, None


class MessageListCreateView(APIView):
    """GET/POST /api/affectations/<pk>/messages/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        aff, err = _check_participant(pk, request.user)
        if err:
            return err
        msgs = aff.messages.all()
        msgs.filter(lu=False).exclude(expediteur=request.user).update(lu=True)
        return Response(MessageSerializer(msgs, many=True).data)

    def post(self, request, pk):
        aff, err = _check_participant(pk, request.user)
        if err:
            return err
        serializer = MessageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        msg = serializer.save(affectation=aff, expediteur=request.user)

        recipient = aff.directeur if request.user == aff.etudiant.user else aff.etudiant.user
        from accounts.models import Notification
        Notification.objects.create(
            destinataire=recipient,
            titre=f'Nouveau message de {request.user.get_full_name() or request.user.username}',
            message=msg.contenu[:120],
            type_notif='MESSAGE',
            lien=f'/chat/{pk}',
        )
        return Response(MessageSerializer(msg).data, status=201)


class MessagesRecusView(APIView):
    """GET /api/messages/recus/ — 20 derniers messages reçus (pas envoyés par soi)"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from django.db.models import Q
        user = request.user
        msgs = (
            Message.objects
            .filter(
                Q(affectation__etudiant__user=user) | Q(affectation__directeur=user)
            )
            .exclude(expediteur=user)
            .select_related('expediteur', 'affectation')
            .order_by('-date_envoi')[:20]
        )
        return Response([{
            'id': m.id,
            'contenu': m.contenu,
            'expediteur_nom': m.expediteur.get_full_name() or m.expediteur.username,
            'date_envoi': m.date_envoi.isoformat(),
            'lu': m.lu,
            'affectation_id': m.affectation_id,
        } for m in msgs])


# ══════════════════════════════════════════════════════════════════════════
# RENDEZ-VOUS
# ══════════════════════════════════════════════════════════════════════════

class RendezVousListCreateView(APIView):
    """GET/POST /api/affectations/<pk>/rendez-vous/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        aff, err = _check_participant(pk, request.user)
        if err:
            return err
        return Response(RendezVousSerializer(aff.rendez_vous.all(), many=True).data)

    def post(self, request, pk):
        aff, err = _check_participant(pk, request.user)
        if err:
            return err
        serializer = RendezVousSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        propose_par = 'ETUDIANT' if request.user.role == 'STUDENT' else 'DIRECTEUR'
        rdv = serializer.save(affectation=aff, propose_par=propose_par)

        recipient = aff.directeur if request.user == aff.etudiant.user else aff.etudiant.user
        from accounts.models import Notification
        Notification.objects.create(
            destinataire=recipient,
            titre='Rendez-vous proposé',
            message=(
                f'Rendez-vous proposé pour le {rdv.date_heure.strftime("%d/%m/%Y à %H:%M")}.'
                f'{(" — " + rdv.lieu) if rdv.lieu else ""}'
            ),
            type_notif='RENDEZ_VOUS',
            lien=f'/chat/{pk}',
        )
        return Response(RendezVousSerializer(rdv).data, status=201)


class RendezVousDetailView(APIView):
    """GET/PATCH /api/rendez-vous/<pk>/"""
    permission_classes = [permissions.IsAuthenticated]

    def _get(self, pk):
        try:
            return RendezVous.objects.select_related(
                'affectation__etudiant__user', 'affectation__directeur'
            ).get(pk=pk)
        except RendezVous.DoesNotExist:
            return None

    def get(self, request, pk):
        rdv = self._get(pk)
        if not rdv:
            return Response({'detail': 'Introuvable.'}, status=404)
        _, err = _check_participant(rdv.affectation_id, request.user)
        if err:
            return err
        return Response(RendezVousSerializer(rdv).data)

    def patch(self, request, pk):
        rdv = self._get(pk)
        if not rdv:
            return Response({'detail': 'Introuvable.'}, status=404)
        aff = rdv.affectation
        _, err = _check_participant(aff.id, request.user)
        if err:
            return err

        nouveau_statut = request.data.get('statut')
        if nouveau_statut in ('CONFIRME', 'ANNULE'):
            rdv.statut = nouveau_statut
        for field in ('date_heure', 'lieu', 'description'):
            if field in request.data:
                setattr(rdv, field, request.data[field])
        rdv.save()

        if nouveau_statut in ('CONFIRME', 'ANNULE'):
            recipient = aff.directeur if request.user == aff.etudiant.user else aff.etudiant.user
            label = 'confirmé' if nouveau_statut == 'CONFIRME' else 'annulé'
            from accounts.models import Notification
            Notification.objects.create(
                destinataire=recipient,
                titre=f'Rendez-vous {label}',
                message=f'Le rendez-vous du {rdv.date_heure.strftime("%d/%m/%Y à %H:%M")} a été {label}.',
                type_notif='RENDEZ_VOUS',
                lien=f'/chat/{aff.id}',
            )
        return Response(RendezVousSerializer(rdv).data)


class DirecteurPlanningView(APIView):
    """GET /api/directeur/planning/ — tous les rendez-vous du directeur connecté."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        rdvs = RendezVous.objects.filter(
            affectation__directeur=request.user
        ).select_related('affectation__etudiant__user', 'affectation__directeur').order_by('date_heure')
        return Response(RendezVousSerializer(rdvs, many=True).data)


# ══════════════════════════════════════════════════════════════════════════
# NOTES UE — SERVICE EXAMEN
# ══════════════════════════════════════════════════════════════════════════

class ExamenNotesEtudiantView(APIView):
    """
    GET  /api/examen/etudiants/<etudiant_id>/notes/
         Retourne toutes les UE de la filière + leur note actuelle pour l'étudiant.
    """
    permission_classes = [permissions.IsAuthenticated]

    _ALLOWED = ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN')

    def get(self, request, etudiant_id):
        if request.user.role not in self._ALLOWED:
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.select_related('user', 'filiere').get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        filiere = etudiant.filiere_effective
        if not filiere:
            return Response({'detail': "L'étudiant n'a pas de filière assignée."}, status=400)

        ues = UniteEnseignement.objects.filter(filiere=filiere).order_by('semestre', 'code_ue')
        notes_map = {
            n.ue_id: n
            for n in NoteEtudiant.objects.filter(etudiant=etudiant, ue__in=ues)
        }

        result = []
        for ue in ues:
            note_obj = notes_map.get(ue.id)
            result.append({
                'ue_id':            ue.id,
                'code_ue':          ue.code_ue,
                'libelle':          ue.libelle,
                'semestre':         ue.semestre,
                'credits':          ue.credits_ects,
                'est_informatique': ue.est_informatique,
                'note':     note_obj.note     if note_obj else None,
                'statut':   note_obj.statut   if note_obj else 'NON_SAISI',
                'annee':    note_obj.annee_academique if note_obj else '',
            })

        return Response({
            'etudiant_id':  etudiant.id,
            'etudiant_nom': etudiant.user.get_full_name(),
            'matricule':    etudiant.matricule,
            'filiere':      filiere.nom,
            'ues':          result,
        })


class MesNotesView(APIView):
    """GET /api/etudiant/mes-notes/ — étudiant consulte son propre relevé de notes."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role != 'STUDENT':
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.select_related('user', 'filiere').get(user=request.user)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Profil étudiant introuvable.'}, status=404)

        notes = (
            NoteEtudiant.objects
            .filter(etudiant=etudiant)
            .select_related('ue')
            .order_by('-annee_academique', 'ue__code_ue')
        )

        from collections import defaultdict
        par_annee: dict = defaultdict(list)
        for n in notes:
            par_annee[n.annee_academique or 'N/A'].append({
                'id':              n.id,
                'ue_code':         n.ue.code_ue,
                'ue_libelle':      n.ue.libelle,
                'note':            n.note,
                'statut':          n.statut,
                'annee_academique': n.annee_academique,
            })

        annees = [
            {
                'annee':       annee,
                'notes':       lignes,
                'nb_validees': sum(1 for l in lignes if l['statut'] == 'VALIDE'),
                'nb_total':    len(lignes),
            }
            for annee, lignes in sorted(par_annee.items(), reverse=True)
        ]

        return Response({
            'etudiant': {
                'nom':       etudiant.user.last_name,
                'prenom':    etudiant.user.first_name,
                'matricule': etudiant.matricule,
                'filiere':   str(etudiant.filiere) if etudiant.filiere else '',
            },
            'annees': annees,
        })


class ExamenSaisirNotesView(APIView):
    """
    POST /api/examen/etudiants/<etudiant_id>/saisir/
    Body : { "annee": "2025-2026", "notes": [{"ue_id": 1, "note": 12.5}, ...] }

    - Crée/met à jour les NoteEtudiant.
    - Pour chaque UE échouée : crée un Rattrapage (frais=0, calculé par Recouvrement).
    - Envoie un relevé de notes à l'étudiant (sans prix).
    - Alerte le Service Recouvrement avec la liste des UE échouées (sans prix).
    """
    permission_classes = [permissions.IsAuthenticated]

    _ALLOWED = ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN')

    def post(self, request, etudiant_id):
        if request.user.role not in self._ALLOWED:
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.select_related('user', 'filiere').get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        annee = request.data.get('annee', '2025-2026')
        notes_data = request.data.get('notes', [])

        if not notes_data:
            return Response({'detail': 'Aucune note fournie.'}, status=400)

        from datetime import timedelta as td

        saisies   = []  # toutes les notes saisies (pour le relevé)
        echouees  = []  # UE avec note < 10

        for item in notes_data:
            ue_id   = item.get('ue_id')
            note_val = item.get('note')
            if ue_id is None or note_val is None:
                continue
            try:
                ue = UniteEnseignement.objects.get(id=ue_id)
            except UniteEnseignement.DoesNotExist:
                continue

            note_val = float(note_val)
            statut   = 'VALIDE' if note_val >= 10 else 'ECHOUE'

            NoteEtudiant.objects.update_or_create(
                etudiant=etudiant,
                ue=ue,
                annee_academique=annee,
                defaults={'note': note_val, 'statut': statut},
            )
            saisies.append({'ue': ue, 'note': note_val, 'statut': statut})

            if statut == 'ECHOUE':
                echouees.append({'ue': ue, 'note': note_val})
                Rattrapage.objects.get_or_create(
                    etudiant=etudiant,
                    ue=ue,
                    defaults={
                        'date':     tz.now() + td(days=30),
                        'statut':   'EN_ATTENTE_PAIEMENT',
                        'frais':    0,
                        'cree_par': request.user,
                    },
                )

        from accounts.models import Notification, User as AuthUser

        nom_etudiant = etudiant.user.get_full_name()
        matricule    = etudiant.matricule

        # ── Relevé de notes → étudiant (notes uniquement, sans prix) ────
        lignes_releve = "\n".join(
            f"  {'✔' if s['statut'] == 'VALIDE' else '✘'} [{s['ue'].code_ue}] {s['ue'].libelle}"
            f" — {s['note']:.1f}/20 ({'Validé' if s['statut'] == 'VALIDE' else 'Échoué'})"
            for s in saisies
        )
        msg_releve = (
            f"Bonjour {etudiant.user.first_name},\n\n"
            f"Le Service des Examens vient de saisir vos notes pour l'année {annee}.\n\n"
            f"RELEVÉ DE NOTES\n"
            f"{'─' * 50}\n"
            f"{lignes_releve}\n\n"
            f"UE validées : {sum(1 for s in saisies if s['statut'] == 'VALIDE')} / {len(saisies)}\n"
        )
        if echouees:
            msg_releve += (
                f"\nVous avez {len(echouees)} UE(s) échouée(s). "
                f"Vous recevrez prochainement la facture de rattrapage du Service de Recouvrement."
            )

        Notification.objects.create(
            destinataire=etudiant.user,
            titre=f'Relevé de notes — {annee} ({len(saisies)} UE(s) saisies)',
            message=msg_releve,
            type_notif='RATTRAPAGE',
            lien='/etudiant/notes',
        )

        if not echouees:
            return Response({
                'message':     'Notes enregistrées — aucune UE échouée. Relevé envoyé à l\'étudiant.',
                'nb_echouees': 0,
                'nb_saisies':  len(saisies),
            })

        # ── Alerte Service Recouvrement (sans calcul de prix) ────────────
        lignes_echecs = "\n".join(
            f"  • [{e['ue'].code_ue}] {e['ue'].libelle}"
            f" — {e['note']:.1f}/20"
            f" — {e['ue'].credits_ects} crédit(s)"
            f" — {'Informatique' if e['ue'].est_informatique else 'Non-informatique'}"
            for e in echouees
        )
        msg_recouvrement = (
            f"DEMANDE DE FACTURATION — RATTRAPAGE\n\n"
            f"Étudiant : {nom_etudiant} (Matricule : {matricule})\n"
            f"Filière : {etudiant.filiere_choisie}\n"
            f"Année académique : {annee}\n\n"
            f"UE(s) échouée(s) à facturer ({len(echouees)}) :\n{lignes_echecs}\n\n"
            f"Tarifs en vigueur : 8 000 FCFA/crédit (informatique) · 5 000 FCFA/crédit (non-informatique)\n"
            f"Merci de préparer et envoyer la facture à l'étudiant depuis votre tableau de bord."
        )

        agents_recouvrement = AuthUser.objects.filter(role='SERVICE_RECOUVREMENT', is_active=True)
        for agent in agents_recouvrement:
            Notification.objects.create(
                destinataire=agent,
                titre=f'Facturation à préparer — {nom_etudiant} ({len(echouees)} UE échouée(s))',
                message=msg_recouvrement,
                type_notif='RATTRAPAGE',
                lien='/recouvrement/rattrapages',
            )

        return Response({
            'message':     f'{len(echouees)} UE(s) échouée(s). Relevé envoyé à l\'étudiant — Recouvrement alerté.',
            'nb_echouees': len(echouees),
            'nb_saisies':  len(saisies),
        }, status=status.HTTP_201_CREATED)


# ══════════════════════════════════════════════════════════════════════════
# RECOUVREMENT — FACTURATION RATTRAPAGE
# ══════════════════════════════════════════════════════════════════════════

class RecouvrementPendingView(APIView):
    """
    GET /api/recouvrement/pending/
    Retourne les étudiants ayant des rattrapages sans facture envoyée,
    groupés par étudiant avec le montant estimé calculé.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        rattrapages = (
            Rattrapage.objects
            .filter(facture_envoyee=False, statut='EN_ATTENTE_PAIEMENT')
            .select_related('etudiant__user', 'ue')
        )

        # Grouper par étudiant
        groupes: dict = {}
        for r in rattrapages:
            eid = r.etudiant.id
            if eid not in groupes:
                groupes[eid] = {
                    'etudiant_id':  eid,
                    'nom':          r.etudiant.user.get_full_name(),
                    'matricule':    r.etudiant.matricule,
                    'filiere':      r.etudiant.filiere_choisie,
                    'rattrapages':  [],
                    'total_estime': 0,
                }
            tarif    = 8000 if r.ue.est_informatique else 5000
            montant  = r.ue.credits_ects * tarif
            groupes[eid]['rattrapages'].append({
                'id':              r.id,
                'ue_code':         r.ue.code_ue,
                'ue_libelle':      r.ue.libelle,
                'credits':         r.ue.credits_ects,
                'est_informatique': r.ue.est_informatique,
                'tarif_credit':    tarif,
                'montant':         montant,
            })
            groupes[eid]['total_estime'] += montant

        return Response(list(groupes.values()))


class RecouvrementEnvoyerFactureView(APIView):
    """
    POST /api/recouvrement/etudiants/<etudiant_id>/facturer/
    Calcule les frais réels (credits × tarif), met à jour les Rattrapages,
    et envoie la facture détaillée à l'étudiant.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, etudiant_id):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        try:
            etudiant = StudentProfile.objects.select_related('user').get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)

        rattrapages = Rattrapage.objects.filter(
            etudiant=etudiant,
            facture_envoyee=False,
            statut='EN_ATTENTE_PAIEMENT',
        ).select_related('ue')

        if not rattrapages.exists():
            return Response({'detail': 'Aucun rattrapage en attente de facturation.'}, status=400)

        lignes   = []
        total    = 0
        ids_upd  = []

        for r in rattrapages:
            tarif   = 8000 if r.ue.est_informatique else 5000
            montant = r.ue.credits_ects * tarif
            r.frais           = montant
            r.facture_envoyee = True
            r.save(update_fields=['frais', 'facture_envoyee'])
            total += montant
            ids_upd.append(r.id)
            type_label = "Informatique" if r.ue.est_informatique else "Non-informatique"
            lignes.append(
                f"  • [{r.ue.code_ue}] {r.ue.libelle}\n"
                f"    {r.ue.credits_ects} crédit(s) × {tarif:,} FCFA ({type_label}) = {montant:,} FCFA"
            )

        from accounts.models import Notification

        msg_facture = (
            f"Bonjour {etudiant.user.first_name},\n\n"
            f"Voici votre FACTURE DE RATTRAPAGE émise par le Service de Recouvrement.\n\n"
            f"{'─' * 50}\n"
            + "\n".join(lignes) +
            f"\n{'─' * 50}\n"
            f"TOTAL À PAYER : {total:,} FCFA\n\n"
            f"Merci de vous acquitter de ce montant auprès du Service de Recouvrement "
            f"afin de pouvoir vous inscrire aux examens de rattrapage.\n\n"
            f"Pièce justificative de paiement à soumettre via votre espace étudiant."
        )

        Notification.objects.create(
            destinataire=etudiant.user,
            titre=f'Facture de rattrapage — {total:,} FCFA ({len(lignes)} UE(s))',
            message=msg_facture,
            type_notif='RATTRAPAGE',
            lien='/etudiant/rattrapages',
        )

        return Response({
            'message':          f'Facture envoyée à {etudiant.user.get_full_name()}.',
            'nb_rattrapages':   len(ids_upd),
            'total_fcfa':       total,
        }, status=status.HTTP_200_OK)


# ══════════════════════════════════════════════════════════════════════════
# SUIVI MÉMOIRE PAR ÉTAPES
# ══════════════════════════════════════════════════════════════════════════

def _docx_to_pdf_bytes(file_field) -> bytes:
    """Convert a DOCX FileField to PDF bytes using mammoth + weasyprint."""
    import mammoth, weasyprint
    file_field.seek(0)
    result = mammoth.convert_to_html(file_field)
    html = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<style>
  body{{font-family:Arial,sans-serif;margin:40px;line-height:1.7;font-size:11pt;color:#1a1a1a;}}
  h1,h2,h3{{color:#0F2237;margin-top:18px;}}
  p{{margin-bottom:8px;}} table{{border-collapse:collapse;width:100%;}}
  td,th{{border:1px solid #ccc;padding:6px 10px;}}
  img{{max-width:100%;}}
</style>
</head><body>{result.value}</body></html>"""
    return weasyprint.HTML(string=html).write_pdf()


def _serialize_etape(e: SuiviMemoireEtape, request=None) -> dict:
    fichier_url = None
    if e.fichier:
        try:
            fichier_url = request.build_absolute_uri(e.fichier.url) if request else e.fichier.url
        except Exception:
            pass
    correction_url = None
    if e.fichier_correction:
        try:
            correction_url = request.build_absolute_uri(e.fichier_correction.url) if request else e.fichier_correction.url
        except Exception:
            pass
    return {
        'id':                      e.id,
        'ordre':                   e.ordre,
        'titre':                   e.titre,
        'description':             e.description,
        'statut':                  e.statut,
        'remarques':               e.remarques,
        'fichier_url':             fichier_url,
        'fichier_nom':             e.fichier_nom or '',
        'fichier_correction_url':  correction_url,
        'fichier_correction_nom':  e.fichier_correction_nom or '',
        'date_soumission':         e.date_soumission.isoformat() if e.date_soumission else None,
        'date_validation':         e.date_validation.isoformat() if e.date_validation else None,
        'valide_par_nom':          e.valide_par.get_full_name() if e.valide_par else None,
    }


class SuiviMemoireView(APIView):
    """
    GET /api/affectations/<pk>/suivi/
    Retourne les 9 étapes du suivi mémoire (créées automatiquement si absentes).
    Accessible à l'étudiant concerné et à son directeur.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_affectation(self, pk, user):
        try:
            aff = AffectationDirecteur.objects.select_related(
                'etudiant__user', 'directeur'
            ).get(pk=pk)
        except AffectationDirecteur.DoesNotExist:
            return None, None
        role = user.role
        if role == 'STUDENT' and aff.etudiant.user != user:
            return None, None
        if role in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER') and aff.directeur != user:
            return None, None
        return aff, role

    def get(self, request, pk):
        aff, role = self._get_affectation(pk, request.user)
        if aff is None:
            return Response({'detail': 'Introuvable ou accès refusé.'}, status=404)
        creer_etapes_suivi(aff)
        etapes = SuiviMemoireEtape.objects.filter(affectation=aff)
        return Response({
            'affectation_id': aff.id,
            'etudiant':       aff.etudiant.user.get_full_name(),
            'directeur':      aff.directeur.get_full_name(),
            'etapes':         [_serialize_etape(e, request) for e in etapes],
        })


class SuiviSoumettreView(APIView):
    """
    POST /api/affectations/<pk>/suivi/<etape_id>/soumettre/
    L'étudiant soumet une étape pour relecture par le directeur.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk, etape_id):
        if request.user.role != 'STUDENT':
            return Response({'detail': 'Réservé à l\'étudiant.'}, status=403)
        try:
            aff = AffectationDirecteur.objects.get(pk=pk, etudiant__user=request.user)
        except AffectationDirecteur.DoesNotExist:
            return Response({'detail': 'Affectation introuvable.'}, status=404)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation=aff)
        except SuiviMemoireEtape.DoesNotExist:
            return Response({'detail': 'Étape introuvable.'}, status=404)

        if etape.statut not in ('EN_COURS', 'EN_REVISION'):
            return Response({'detail': f'Impossible de soumettre une étape au statut « {etape.statut} ».'}, status=400)

        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({'detail': 'Un document est obligatoire pour soumettre une étape.'}, status=400)

        etape.fichier         = fichier
        etape.fichier_nom     = fichier.name
        etape.statut          = 'SOUMIS'
        etape.date_soumission = tz.now()
        etape.remarques       = ''
        etape.save(update_fields=['statut', 'date_soumission', 'remarques', 'fichier', 'fichier_nom'])

        from accounts.models import Notification
        Notification.objects.create(
            destinataire=aff.directeur,
            titre=f'[Suivi mémoire] {aff.etudiant.user.get_full_name()} — {etape.titre}',
            message=(
                f"L'étudiant {aff.etudiant.user.get_full_name()} "
                f"vient de soumettre l'étape {etape.ordre} de son mémoire pour relecture.\n\n"
                f"Étape : {etape.titre}\n\n"
                f"Connectez-vous pour consulter et apporter vos remarques ou valider cette étape."
            ),
            type_notif='MESSAGE',
            lien=f'/directeur/suivi?open={aff.id}',
        )
        return Response({'message': 'Étape soumise. Votre directeur est notifié.', 'etape': _serialize_etape(etape, request)})


class SuiviRemarquerView(APIView):
    """
    POST /api/affectations/<pk>/suivi/<etape_id>/corriger/
    Le directeur renvoie l'étape en révision avec des remarques.
    Body : { "remarques": "..." }
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk, etape_id):
        if request.user.role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Réservé au directeur de mémoire.'}, status=403)
        try:
            aff = AffectationDirecteur.objects.get(pk=pk, directeur=request.user)
        except AffectationDirecteur.DoesNotExist:
            return Response({'detail': 'Affectation introuvable.'}, status=404)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation=aff)
        except SuiviMemoireEtape.DoesNotExist:
            return Response({'detail': 'Étape introuvable.'}, status=404)

        if etape.statut != 'SOUMIS':
            return Response({'detail': 'L\'étape doit être au statut SOUMIS.'}, status=400)

        remarques = request.data.get('remarques', '').strip()
        if not remarques:
            return Response({'detail': 'Les remarques sont obligatoires.'}, status=400)

        etape.statut    = 'EN_REVISION'
        etape.remarques = remarques
        etape.save(update_fields=['statut', 'remarques'])

        from accounts.models import Notification
        Notification.objects.create(
            destinataire=aff.etudiant.user,
            titre=f'[Suivi mémoire] Corrections demandées — {etape.titre}',
            message=(
                f"Votre directeur {aff.directeur.get_full_name()} a examiné l'étape "
                f"{etape.ordre} de votre mémoire et demande des corrections.\n\n"
                f"Étape : {etape.titre}\n\n"
                f"Remarques du directeur :\n{remarques}\n\n"
                f"Veuillez effectuer les corrections puis re-soumettre l'étape."
            ),
            type_notif='MESSAGE',
            lien='/etudiant/suivi-memoire',
        )
        return Response({'message': 'Corrections envoyées. L\'étudiant est notifié.', 'etape': _serialize_etape(etape, request)})


class SuiviValiderView(APIView):
    """
    POST /api/affectations/<pk>/suivi/<etape_id>/valider/
    Le directeur valide une étape → déverrouille automatiquement la suivante.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk, etape_id):
        if request.user.role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Réservé au directeur de mémoire.'}, status=403)
        try:
            aff = AffectationDirecteur.objects.get(pk=pk, directeur=request.user)
        except AffectationDirecteur.DoesNotExist:
            return Response({'detail': 'Affectation introuvable.'}, status=404)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation=aff)
        except SuiviMemoireEtape.DoesNotExist:
            return Response({'detail': 'Étape introuvable.'}, status=404)

        if etape.statut != 'SOUMIS':
            return Response({'detail': 'L\'étape doit être au statut SOUMIS pour être validée.'}, status=400)

        etape.statut          = 'VALIDE'
        etape.date_validation = tz.now()
        etape.valide_par      = request.user
        etape.save(update_fields=['statut', 'date_validation', 'valide_par'])

        # Déverrouiller l'étape suivante
        prochaine_debloquee = None
        try:
            prochaine = SuiviMemoireEtape.objects.get(affectation=aff, ordre=etape.ordre + 1)
            if prochaine.statut == 'VERROUILLE':
                prochaine.statut = 'EN_COURS'
                prochaine.save(update_fields=['statut'])
                prochaine_debloquee = prochaine.titre
        except SuiviMemoireEtape.DoesNotExist:
            pass

        from accounts.models import Notification
        msg_etudiant = (
            f"Félicitations ! Votre directeur {aff.directeur.get_full_name()} a validé l'étape "
            f"{etape.ordre} de votre mémoire.\n\n"
            f"Étape validée : {etape.titre}\n"
        )
        if prochaine_debloquee:
            msg_etudiant += f"\nVous pouvez maintenant commencer l'étape suivante :\n➡ {prochaine_debloquee}"
        else:
            msg_etudiant += "\n🎉 Toutes les étapes sont validées ! Votre mémoire est complet."

        Notification.objects.create(
            destinataire=aff.etudiant.user,
            titre=f'[Suivi mémoire] ✅ Étape {etape.ordre} validée — {etape.titre}',
            message=msg_etudiant,
            type_notif='MESSAGE',
            lien='/etudiant/suivi-memoire',
        )
        return Response({
            'message':              f'Étape {etape.ordre} validée.',
            'prochaine_debloquee':  prochaine_debloquee,
            'etape':                _serialize_etape(etape, request),
        })


class SuiviResetEtapeView(APIView):
    """
    POST /api/affectations/<pk>/suivi/<etape_id>/reset/
    Le directeur remet une étape VALIDE à EN_COURS (pour permettre une nouvelle soumission).
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk, etape_id):
        if request.user.role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Réservé au directeur de mémoire.'}, status=403)
        try:
            aff = AffectationDirecteur.objects.get(pk=pk, directeur=request.user)
        except AffectationDirecteur.DoesNotExist:
            return Response({'detail': 'Affectation introuvable.'}, status=404)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation=aff)
        except SuiviMemoireEtape.DoesNotExist:
            return Response({'detail': 'Étape introuvable.'}, status=404)

        etape.statut          = 'EN_COURS'
        etape.date_validation = None
        etape.valide_par      = None
        etape.save(update_fields=['statut', 'date_validation', 'valide_par'])
        return Response({'message': 'Étape réinitialisée à EN_COURS.', 'etape': _serialize_etape(etape, request)})


class SuiviApercuPdfView(APIView):
    """
    GET /api/affectations/<pk>/suivi/<etape_id>/apercu/
    Retourne le document soumis par l'étudiant en PDF (convertit DOCX→PDF si besoin).
    Réservé au directeur — permet l'affichage inline dans l'iframe.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, etape_id):
        role = request.user.role
        if role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return HttpResponse(status=403)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation_id=pk)
        except SuiviMemoireEtape.DoesNotExist:
            return HttpResponse(status=404)

        if not etape.fichier:
            return HttpResponse(b'Aucun document soumis.', status=404,
                                content_type='text/plain; charset=utf-8')

        nom = etape.fichier_nom or Path(etape.fichier.name).name
        ext = Path(nom).suffix.lower()

        if ext == '.pdf':
            return FileResponse(etape.fichier.open('rb'),
                                content_type='application/pdf', as_attachment=False,
                                filename=nom)
        try:
            pdf_bytes = _docx_to_pdf_bytes(etape.fichier)
            resp = HttpResponse(pdf_bytes, content_type='application/pdf')
            resp['Content-Disposition'] = f'inline; filename="{Path(nom).stem}.pdf"'
            return resp
        except Exception:
            return FileResponse(etape.fichier.open('rb'), as_attachment=True, filename=nom)


class SuiviTelechargerWordView(APIView):
    """
    GET /api/affectations/<pk>/suivi/<etape_id>/telecharger-word/
    Télécharge le document de l'étudiant au format Word (.docx) pour annotation.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, etape_id):
        role = request.user.role
        if role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return HttpResponse(status=403)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation_id=pk)
        except SuiviMemoireEtape.DoesNotExist:
            return HttpResponse(status=404)

        if not etape.fichier:
            return HttpResponse(status=404)

        nom = etape.fichier_nom or Path(etape.fichier.name).name
        resp = FileResponse(etape.fichier.open('rb'), as_attachment=True, filename=nom)
        resp['Content-Type'] = (
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            if nom.lower().endswith('.docx') else
            'application/octet-stream'
        )
        return resp


class SuiviDeposerCorrectionView(APIView):
    """
    POST /api/affectations/<pk>/suivi/<etape_id>/deposer-correction/
    Le directeur dépose son document corrigé (Word ou PDF).
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes     = [MultiPartParser, FormParser]

    def post(self, request, pk, etape_id):
        role = request.user.role
        if role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation_id=pk)
        except SuiviMemoireEtape.DoesNotExist:
            return Response({'detail': 'Introuvable.'}, status=404)

        fichier = request.FILES.get('fichier_correction')
        if not fichier:
            return Response({'detail': 'Fichier manquant.'}, status=400)

        etape.fichier_correction     = fichier
        etape.fichier_correction_nom = fichier.name
        etape.save(update_fields=['fichier_correction', 'fichier_correction_nom'])

        from accounts.models import Notification
        Notification.objects.create(
            destinataire=etape.affectation.etudiant.user,
            titre=f'[Correction] {etape.titre} — document annoté disponible',
            message=(
                f'Votre directeur a déposé le document corrigé pour l\'étape '
                f'« {etape.titre} ». Téléchargez-le depuis votre suivi mémoire.'
            ),
            type_notif='MESSAGE',
            lien='/etudiant/suivi-memoire',
        )

        return Response({'message': 'Correction déposée.',
                         'etape': _serialize_etape(etape, request)})


class SuiviCorrectionPdfView(APIView):
    """
    GET /api/affectations/<pk>/suivi/<etape_id>/correction-pdf/
    L'étudiant télécharge la correction du directeur en PDF
    (convertit DOCX→PDF si le directeur a déposé un Word).
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, etape_id):
        role = request.user.role
        try:
            etape = SuiviMemoireEtape.objects.get(id=etape_id, affectation_id=pk)
        except SuiviMemoireEtape.DoesNotExist:
            return HttpResponse(status=404)

        if role == 'STUDENT':
            student = get_student_or_none(request.user)
            if not student or etape.affectation.etudiant != student:
                return HttpResponse(status=403)
        elif role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return HttpResponse(status=403)

        if not etape.fichier_correction:
            return HttpResponse(b'Aucune correction disponible.', status=404,
                                content_type='text/plain; charset=utf-8')

        nom = etape.fichier_correction_nom or Path(etape.fichier_correction.name).name
        ext = Path(nom).suffix.lower()

        if ext == '.pdf':
            return FileResponse(etape.fichier_correction.open('rb'),
                                content_type='application/pdf', as_attachment=True,
                                filename=nom)
        try:
            pdf_bytes = _docx_to_pdf_bytes(etape.fichier_correction)
            stem = Path(nom).stem
            resp = HttpResponse(pdf_bytes, content_type='application/pdf')
            resp['Content-Disposition'] = f'attachment; filename="{stem}_corrige.pdf"'
            return resp
        except Exception:
            return FileResponse(etape.fichier_correction.open('rb'),
                                as_attachment=True, filename=nom)


class DirecteurSuiviListView(APIView):
    """
    GET /api/directeur/suivi/
    Retourne tous les étudiants du directeur avec leurs étapes de suivi (lazy-créées).
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER'):
            return Response({'detail': 'Non autorisé.'}, status=403)

        affectations = AffectationDirecteur.objects.filter(
            directeur=request.user, statut='ACCEPTE'
        ).select_related('etudiant__user', 'etudiant')

        result = []
        for aff in affectations:
            creer_etapes_suivi(aff)
            etapes = SuiviMemoireEtape.objects.filter(affectation=aff)
            nb_validees = etapes.filter(statut='VALIDE').count()
            nb_soumises = etapes.filter(statut='SOUMIS').count()
            result.append({
                'affectation_id': aff.id,
                'etudiant_nom':   aff.etudiant.user.get_full_name(),
                'matricule':      aff.etudiant.matricule,
                'nb_etapes':      etapes.count(),
                'nb_validees':    nb_validees,
                'nb_soumises':    nb_soumises,
                'etapes':         [_serialize_etape(e, request) for e in etapes],
            })
        return Response(result)
