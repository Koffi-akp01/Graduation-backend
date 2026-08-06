from django.utils import timezone
from rest_framework import viewsets, permissions, serializers as drf_serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Bordereau, TarifScolarite, PaiementScolarite, EngagementPaiement
from .serializers import BordereauSerializer
from accounts.permissions import IsRecouvrement, IsRecouvrementOrAdmin, IsStudent
from academic.models import StudentProfile


class BordereauViewSet(viewsets.ModelViewSet):
    serializer_class = BordereauSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [IsStudent()]
        if self.action in ['update', 'partial_update', 'destroy', 'valider']:
            return [IsRecouvrement()]
        if self.action in ['alertes', 'stats']:
            return [IsRecouvrementOrAdmin()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        if user.role in ['SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN']:
            return Bordereau.objects.all().order_by('-date_depot')
        if user.role == 'STUDENT':
            return Bordereau.objects.filter(etudiant__user=user).order_by('-date_depot')
        return Bordereau.objects.none()

    def perform_create(self, serializer):
        student = StudentProfile.objects.get(user=self.request.user)
        serializer.save(etudiant=student)

    @action(detail=False, methods=['get'])
    def stats(self, _request):
        qs = Bordereau.objects.all()
        total_etudiants = StudentProfile.objects.count()
        return Response({
            'total':          qs.count(),
            'valides':        qs.filter(est_valide=True).count(),
            'en_attente':     qs.filter(est_valide=False).count(),
            'non_soumis':     total_etudiants - StudentProfile.objects.filter(
                                  paiements__isnull=False).distinct().count(),
        })

    @action(detail=False, methods=['get'])
    def alertes(self, _request):
        """Retourne les étudiants dont le paiement n'est pas encore validé."""
        etudiants = StudentProfile.objects.select_related('user').prefetch_related('paiements')
        result = []
        for etudiant in etudiants:
            bordereaux = etudiant.paiements.all()
            if bordereaux.filter(est_valide=True).exists():
                continue  # déjà en règle
            en_attente = bordereaux.filter(est_valide=False).order_by('-date_depot').first()
            result.append({
                'etudiant_id':      etudiant.id,
                'matricule':        etudiant.matricule,
                'nom':              etudiant.user.last_name,
                'prenom':           etudiant.user.first_name,
                'email':            etudiant.user.email,
                'filiere':          etudiant.get_filiere_choisie_display() if etudiant.filiere_choisie else '—',
                'bordereau_soumis': en_attente is not None,
                'numero_bordereau': en_attente.numero_bordereau if en_attente else None,
                'montant':          en_attente.montant if en_attente else None,
                'date_soumission':  en_attente.date_depot.isoformat() if en_attente else None,
            })
        result.sort(key=lambda x: (x['bordereau_soumis'], x['nom']))
        return Response(result)

    @action(detail=True, methods=['patch'])
    def valider(self, request, pk=None):  # noqa: ARG002
        bordereau = self.get_object()
        bordereau.est_valide = True
        bordereau.valide_par = request.user
        bordereau.date_validation = timezone.now()
        bordereau.save()

        from accounts.models import Notification, User as AccountUser
        etudiant_nom = bordereau.etudiant.user.get_full_name() or bordereau.etudiant.matricule
        num = bordereau.numero_bordereau
        montant = f"{bordereau.montant:,}".replace(",", " ")

        # Notifier tous les agents du Service Examen
        for se in AccountUser.objects.filter(role='CHEF_SERVICE_EXAM'):
            Notification.objects.create(
                destinataire=se,
                titre=f'💰 Frais soutenance confirmés — {etudiant_nom}',
                message=(
                    f"Le Service Recouvrement a validé le paiement des frais de soutenance "
                    f"de {etudiant_nom}.\n\n"
                    f"Bordereau N° {num} — {montant} FCFA\n\n"
                    f"Cet étudiant est maintenant en règle financièrement. "
                    f"Vérifiez son éligibilité complète pour l'autoriser à soutenir."
                ),
                type_notif='PAIEMENT',
                lien='/examen/conformite',
            )

        # Notifier l'étudiant
        Notification.objects.create(
            destinataire=bordereau.etudiant.user,
            titre='✅ Frais de soutenance confirmés',
            message=(
                f"Votre bordereau N° {num} ({montant} FCFA) a été validé par le Service Recouvrement. "
                f"Vous êtes maintenant en règle pour la soutenance."
            ),
            type_notif='PAIEMENT',
            lien='/etudiant',
        )

        return Response(BordereauSerializer(bordereau).data)


# ══════════════════════════════════════════════════════════════════════════════
# SCOLARITÉ
# ══════════════════════════════════════════════════════════════════════════════

def _annee_numero(etudiant: StudentProfile) -> str:
    """Retourne '1', '2', '3', 'M1' ou 'M2' à partir du profil étudiant."""
    af = (etudiant.annee_formation or '').strip().upper()
    shortcuts = {'L1': '1', 'L2': '2', 'L3': '3', 'M1': 'M1', 'M2': 'M2'}
    if af in shortcuts:
        return shortcuts[af]
    try:
        from datetime import date
        start_year = int(af.split('-')[0])
        today = date.today()
        current_start = today.year if today.month >= 9 else today.year - 1
        mapping = {1: '1', 2: '2', 3: '3', 4: 'M1', 5: 'M2'}
        return mapping.get((current_start - start_year) + 1, '1')
    except Exception:
        return '1'


class TarifScolariteView(APIView):
    """GET /api/scolarite/tarifs/ — grille tarifaire (tout le monde authentifié)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        tarifs = TarifScolarite.objects.all()
        data = [
            {
                'annee':       t.annee,
                'annee_label': t.get_annee_display(),
                'scolarite':   t.scolarite,
                'inscription': t.inscription,
                'total':       t.total,
            }
            for t in tarifs
        ]
        return Response(data)


class ScolariteEtudiantListView(APIView):
    """
    GET  /api/scolarite/etudiants/  — liste des étudiants avec solde scolarité (Recouvrement/Admin)
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        annee_ac = request.query_params.get('annee_academique', '2025-2026')
        etudiants = StudentProfile.objects.select_related('user').all()
        result = []
        for e in etudiants:
            annee_num  = _annee_numero(e)
            tarif      = TarifScolarite.objects.filter(annee=annee_num).first()
            total_du   = tarif.total if tarif else 0
            total_paye = sum(
                p.montant for p in PaiementScolarite.objects.filter(
                    etudiant=e, annee_academique=annee_ac
                )
            )
            engagement = EngagementPaiement.objects.filter(
                etudiant=e, annee_academique=annee_ac, statut__in=('ACTIF', 'EN_RETARD')
            ).first()
            result.append({
                'etudiant_id':      e.id,
                'matricule':        e.matricule,
                'nom':              e.user.last_name,
                'prenom':           e.user.first_name,
                'annee_formation':  annee_num,
                'annee_label':      tarif.get_annee_display() if tarif else '—',
                'total_du':         total_du,
                'total_paye':       total_paye,
                'restant':          max(0, total_du - total_paye),
                'en_regle':         total_paye >= total_du and total_du > 0,
                'a_engagement':     engagement is not None,
                'engagement_statut': engagement.statut if engagement else None,
                'engagement_id':    engagement.id if engagement else None,
            })
        result.sort(key=lambda x: (x['en_regle'], x['nom']))
        return Response(result)


class PaiementScolariteListCreateView(APIView):
    """
    GET  /api/scolarite/paiements/         — historique (Recouvrement/Admin)
    POST /api/scolarite/paiements/         — enregistrer un versement
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        etudiant_id = request.query_params.get('etudiant')
        qs = PaiementScolarite.objects.select_related('etudiant__user', 'valide_par')
        if etudiant_id:
            qs = qs.filter(etudiant_id=etudiant_id)
        data = [
            {
                'id':               p.id,
                'etudiant_id':      p.etudiant_id,
                'etudiant_nom':     p.etudiant.user.get_full_name() or p.etudiant.matricule,
                'matricule':        p.etudiant.matricule,
                'montant':          p.montant,
                'type_paiement':    p.type_paiement,
                'mode_paiement':    p.mode_paiement,
                'reference':        p.reference,
                'annee_academique': p.annee_academique,
                'date_paiement':    p.date_paiement.isoformat(),
                'valide_par_nom':   p.valide_par.get_full_name() if p.valide_par else None,
                'remarques':        p.remarques,
            }
            for p in qs
        ]
        return Response(data)

    def post(self, request):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        d = request.data
        etudiant_id = d.get('etudiant_id')
        montant     = d.get('montant')
        if not etudiant_id or not montant:
            return Response({'detail': 'etudiant_id et montant sont requis.'}, status=400)
        try:
            etudiant = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)
        paiement = PaiementScolarite.objects.create(
            etudiant         = etudiant,
            montant          = int(montant),
            type_paiement    = d.get('type_paiement', 'PARTIEL'),
            mode_paiement    = d.get('mode_paiement', 'ESPECES'),
            reference        = d.get('reference', ''),
            annee_academique = d.get('annee_academique', '2025-2026'),
            remarques        = d.get('remarques', ''),
            valide_par       = request.user,
        )
        # Notifier l'étudiant
        from accounts.models import Notification
        Notification.objects.create(
            destinataire = etudiant.user,
            titre        = f'💰 Versement enregistré — {int(montant):,} FCFA',
            message      = (
                f"Un versement de {int(montant):,} FCFA a été enregistré sur votre compte scolarité "
                f"({paiement.get_type_paiement_display()}).\n"
                f"Référence : {paiement.reference or '—'}"
            ),
            type_notif = 'PAIEMENT',
            lien       = '/etudiant/paiement',
        )
        return Response({'id': paiement.id, 'message': 'Versement enregistré.'}, status=201)


class EngagementListCreateView(APIView):
    """
    GET  /api/scolarite/engagements/   — tous les engagements actifs
    POST /api/scolarite/engagements/   — créer un engagement
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        etudiant_id = request.query_params.get('etudiant')
        qs = EngagementPaiement.objects.select_related('etudiant__user', 'cree_par')
        if etudiant_id:
            qs = qs.filter(etudiant_id=etudiant_id)
        data = [
            {
                'id':               eng.id,
                'etudiant_id':      eng.etudiant_id,
                'etudiant_nom':     eng.etudiant.user.get_full_name() or eng.etudiant.matricule,
                'matricule':        eng.etudiant.matricule,
                'montant_total':    eng.montant_total,
                'frequence':        eng.frequence,
                'frequence_label':  eng.get_frequence_display(),
                'date_debut':       str(eng.date_debut),
                'date_fin_prevue':  str(eng.date_fin_prevue) if eng.date_fin_prevue else None,
                'annee_academique': eng.annee_academique,
                'statut':           eng.statut,
                'statut_label':     eng.get_statut_display(),
                'notes':            eng.notes,
                'date_creation':    eng.date_creation.isoformat(),
            }
            for eng in qs
        ]
        return Response(data)

    def post(self, request):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        d = request.data
        etudiant_id   = d.get('etudiant_id')
        montant_total = d.get('montant_total')
        date_debut    = d.get('date_debut')
        if not all([etudiant_id, montant_total, date_debut]):
            return Response({'detail': 'etudiant_id, montant_total et date_debut sont requis.'}, status=400)
        try:
            etudiant = StudentProfile.objects.get(id=etudiant_id)
        except StudentProfile.DoesNotExist:
            return Response({'detail': 'Étudiant introuvable.'}, status=404)
        eng = EngagementPaiement.objects.create(
            etudiant         = etudiant,
            montant_total    = int(montant_total),
            frequence        = d.get('frequence', 'MENSUEL'),
            date_debut       = date_debut,
            date_fin_prevue  = d.get('date_fin_prevue') or None,
            annee_academique = d.get('annee_academique', '2025-2026'),
            statut           = 'ACTIF',
            notes            = d.get('notes', ''),
            cree_par         = request.user,
        )
        # Notifier l'étudiant
        from accounts.models import Notification
        Notification.objects.create(
            destinataire = etudiant.user,
            titre        = f'📋 Engagement de paiement enregistré',
            message      = (
                f"Un engagement de paiement de {int(montant_total):,} FCFA a été enregistré "
                f"({eng.get_frequence_display()}, à partir du {date_debut}).\n"
                f"Notes : {eng.notes or '—'}"
            ),
            type_notif = 'INFO',
            lien       = '/etudiant/paiement',
        )
        return Response({'id': eng.id, 'message': 'Engagement créé.'}, status=201)


class EngagementDetailView(APIView):
    """PATCH /api/scolarite/engagements/<pk>/ — mettre à jour le statut d'un engagement."""
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        if request.user.role not in ('SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        try:
            eng = EngagementPaiement.objects.get(pk=pk)
        except EngagementPaiement.DoesNotExist:
            return Response({'detail': 'Introuvable.'}, status=404)
        for field in ('statut', 'notes', 'date_fin_prevue'):
            if field in request.data:
                setattr(eng, field, request.data[field])
        eng.save()
        return Response({'id': eng.id, 'statut': eng.statut, 'message': 'Mis à jour.'})
