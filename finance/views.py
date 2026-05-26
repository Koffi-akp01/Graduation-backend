from django.utils import timezone
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Bordereau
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
        if user.role in ['SERVICE_RECOUVREMENT', 'ADMIN_ACADEMIC']:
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
        return Response(BordereauSerializer(bordereau).data)
