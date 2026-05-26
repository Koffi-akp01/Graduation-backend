from rest_framework import viewsets, permissions, parsers, status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from academic.models import StudentProfile
from accounts.permissions import IsStudent, IsStudentOrServiceExamen
from .models import ArchiveDossier, AnnotationDocument, Document, LogEntry, Memoire
from .serializers import DocumentSerializer, MemoireSerializer, MemoireVerificationSerializer

_ARCHIVE_ROLES = ('CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC')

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
        if user.role in ['CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC']:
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

        return Response(DocumentSerializer(document).data, status=201)
    
class VerifierMemoireView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, memoire_id):
        allowed_roles = ['CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC']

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
            'url':              pv_url,
            'signe_president':  arch.pv_signe_president,
            'signe_examinateur':arch.pv_signe_examinateur,
            'signe_directeur':  arch.pv_signe_directeur,
        },
        'note_finale':     arch.note_finale,
        'mention':         arch.mention,
        'commentaire':     arch.commentaire,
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
    """PATCH /api/archives/<id>/signer/ — mise à jour des signatures du PV."""
    permission_classes = [permissions.IsAuthenticated]
    parser_classes     = [MultiPartParser, FormParser]

    def patch(self, request, arch_id):
        if request.user.role not in _ARCHIVE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            arch = ArchiveDossier.objects.get(id=arch_id)
        except ArchiveDossier.DoesNotExist:
            return Response({'detail': 'Archive introuvable.'}, status=404)

        data = request.data
        if 'pv_signe_president'   in data:
            arch.pv_signe_president   = str(data['pv_signe_president']).lower() in ('true', '1')
        if 'pv_signe_examinateur' in data:
            arch.pv_signe_examinateur = str(data['pv_signe_examinateur']).lower() in ('true', '1')
        if 'pv_signe_directeur'   in data:
            arch.pv_signe_directeur   = str(data['pv_signe_directeur']).lower() in ('true', '1')
        if 'note_finale'  in data:
            arch.note_finale  = data['note_finale'] or None
        if 'mention'      in data:
            arch.mention      = data['mention']
        if 'commentaire'  in data:
            arch.commentaire  = data['commentaire']
        if 'pv_fichier' in request.FILES:
            arch.pv_fichier = request.FILES['pv_fichier']

        arch.save()

        LogEntry.objects.create(
            utilisateur=request.user, action='UPDATE',
            objet_type='ArchiveDossier', objet_id=arch.id,
            details={
                'pv_president':   arch.pv_signe_president,
                'pv_examinateur': arch.pv_signe_examinateur,
                'pv_directeur':   arch.pv_signe_directeur,
                'statut':         arch.statut,
            },
        )
        return Response(_serialize_archive(arch, request))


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

_ANNOTATION_WRITE_ROLES = ('INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'ADMIN_ACADEMIC', 'CHEF_SERVICE_EXAM')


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
        if ann.annotateur != request.user and request.user.role not in ('ADMIN_ACADEMIC',):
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
        if ann.annotateur != request.user and request.user.role not in ('ADMIN_ACADEMIC',):
            return Response({'detail': 'Non autorisé.'}, status=403)
        ann.delete()
        return Response(status=204)
