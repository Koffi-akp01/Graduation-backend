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


def _format_log_action(log):
    """Formate une entrée LogEntry en libellé lisible pour le journal d'audit."""
    obj = f"{log.objet_type} #{log.objet_id}"
    d = log.details or {}

    if log.action == 'UPLOAD':
        v = d.get('version')
        return f"Dépôt — {obj}" + (f" (v{v})" if v else "")
    if log.action == 'VALIDER':
        return f"Validation — {obj}"
    if log.action == 'REJETER':
        motif = d.get('motif')
        return f"Rejet — {obj}" + (f" : {motif}" if motif else "")
    if log.action == 'ANALYSE':
        p, ia = d.get('plagiat_score'), d.get('ia_score')
        return f"Analyse — {obj}" + (f" (plagiat {p}% / IA {ia}%)" if p is not None else "")
    if log.action == 'ARCHIVE':
        code = d.get('code_archive')
        return f"Archivage — {obj}" + (f" ({code})" if code else "")
    if log.action == 'UPDATE':
        return f"Mise à jour — {obj}"
    return f"{log.get_action_display()} — {obj}"


class AdminAuditLogsView(APIView):
    """GET /api/admin/audit-logs/ — trace des actions de validation/rejet/analyse/archivage sur les documents."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from documents.models import LogEntry
        entries = LogEntry.objects.select_related('utilisateur').order_by('-date_heure')[:50]
        logs = [
            {
                'id':          e.id,
                'utilisateur': (e.utilisateur.get_full_name() or e.utilisateur.username) if e.utilisateur else 'Système',
                'action':      _format_log_action(e),
                'date':        e.date_heure.isoformat(),
                'ip_address':  '—',
            }
            for e in entries
        ]
        return Response(logs)


class AdminUsersListView(APIView):
    """GET /api/admin/users/"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from accounts.models import User
        role_filter = request.query_params.get('role')
        qs = User.objects.order_by('last_name', 'first_name')
        if role_filter:
            qs = qs.filter(role=role_filter)
        data = [
            {
                'id':         u.id,
                'nom':        u.get_full_name() or u.username,
                'prenom':     u.first_name,
                'last_name':  u.last_name,
                'email':      u.email,
                'username':   u.username,
                'role':       u.get_role_display(),
                'role_code':  u.role,
                'actif':      u.is_active,
                'last_login': u.last_login.isoformat() if u.last_login else None,
            }
            for u in qs
        ]
        return Response(data)


class AdminCreateUserView(APIView):
    """POST /api/admin/users/create/ — créer un utilisateur (ADMIN_ACADEMIC)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if request.user.role not in ('ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        from accounts.models import User

        first_name = request.data.get('first_name', '').strip()
        last_name  = request.data.get('last_name',  '').strip()
        email      = request.data.get('email',      '').strip()
        role       = request.data.get('role',       'STUDENT')
        password   = request.data.get('password',   '')

        if not all([first_name, last_name, email, password]):
            return Response({'detail': 'Prénom, nom, email et mot de passe sont obligatoires.'}, status=400)

        if User.objects.filter(email=email).exists():
            return Response({'detail': 'Cet email est déjà utilisé.'}, status=400)

        # Générer un username unique depuis l'email
        base = email.split('@')[0]
        username, i = base, 1
        while User.objects.filter(username=username).exists():
            username = f"{base}{i}"; i += 1

        user = User.objects.create_user(
            username=username, email=email,
            first_name=first_name, last_name=last_name,
            password=password, role=role,
        )
        return Response({
            'id': user.id, 'nom': user.get_full_name(),
            'email': user.email, 'role': user.get_role_display(),
            'role_code': user.role, 'actif': user.is_active,
        }, status=201)


class AdminToggleUserView(APIView):
    """PATCH /api/admin/users/<pk>/toggle/ — activer ou désactiver un compte."""
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        if request.user.role not in ('ADMIN_ACADEMIC', 'SYSADMIN'):
            return Response({'detail': 'Non autorisé.'}, status=403)
        from accounts.models import User
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            return Response({'detail': 'Utilisateur introuvable.'}, status=404)
        if user.id == request.user.id:
            return Response({'detail': 'Impossible de se désactiver soi-même.'}, status=400)

        user.is_active = not user.is_active
        user.save(update_fields=['is_active'])
        return Response({
            'id': user.id, 'actif': user.is_active,
            'message': 'Compte activé.' if user.is_active else 'Compte désactivé.',
        })
