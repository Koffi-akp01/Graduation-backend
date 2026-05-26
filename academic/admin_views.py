from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import StudentProfile


class AdminGlobalStatsView(APIView):
    """GET /api/admin/stats/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from accounts.models import User
        from finance.models import Bordereau
        from scheduling.models import Soutenance

        total_etudiants = StudentProfile.objects.count()
        soutenances_terminees = Soutenance.objects.filter(est_cloturee=True).count()
        total_soutenances = Soutenance.objects.count()
        taux_reussite = (
            round(soutenances_terminees / total_soutenances * 100, 1)
            if total_soutenances > 0 else 0
        )
        total_paiements = Bordereau.objects.filter(est_valide=True).count()
        total_utilisateurs = User.objects.count()
        utilisateurs_actifs = User.objects.filter(is_active=True).count()

        return Response({
            'total_etudiants':     total_etudiants,
            'soutenances_terminees': soutenances_terminees,
            'taux_reussite':       taux_reussite,
            'total_paiements':     total_paiements,
            'total_utilisateurs':  total_utilisateurs,
            'utilisateurs_actifs': utilisateurs_actifs,
        })


class AdminAuditLogsView(APIView):
    """GET /api/admin/audit-logs/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from accounts.models import User
        users = User.objects.order_by('-last_login')[:50]
        logs = [
            {
                'id':          u.id,
                'utilisateur': u.get_full_name() or u.username,
                'action':      f'Dernière connexion — rôle : {u.get_role_display()}',
                'date':        u.last_login.isoformat() if u.last_login else '',
                'ip_address':  '—',
            }
            for u in users
        ]
        return Response(logs)


class AdminUsersListView(APIView):
    """GET /api/admin/users/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from accounts.models import User
        users = User.objects.order_by('last_name', 'first_name')[:100]
        data = [
            {
                'id':        u.id,
                'nom':       u.get_full_name() or u.username,
                'role':      u.get_role_display(),
                'role_code': u.role,
                'actif':     u.is_active,
            }
            for u in users
        ]
        return Response(data)
