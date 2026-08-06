from django.contrib.auth.hashers import make_password
from rest_framework import permissions, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import User, Notification
from .serializers import MyTokenObtainPairSerializer, UserSerializer


class MyTokenObtainPairView(TokenObtainPairView):
    serializer_class = MyTokenObtainPairSerializer


class UserViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        role_filter = self.request.query_params.get('role')

        _CAN_LIST_ALL = {
            'SYSADMIN', 'ADMIN_ACADEMIC', 'CHARGE_ORGANISATION',
            'CHEF_SERVICE_EXAM', 'SERVICE_RECOUVREMENT',
        }
        qs = User.objects.all() if user.role in _CAN_LIST_ALL else User.objects.filter(id=user.id)

        if role_filter:
            qs = qs.filter(role=role_filter)
        return qs


_MATRICULE_ROLE_MAP = {
    'SA': 'SYSADMIN',
    'DM': 'INTERNAL_TRAINER',
    'DA': 'ADMIN_ACADEMIC',
    'SE': 'CHEF_SERVICE_EXAM',
    'SR': 'SERVICE_RECOUVREMENT',
    'CO': 'CHARGE_ORGANISATION',
    'EX': 'EXAMINER',
}


def _detect_role(matricule: str) -> str:
    prefix = matricule[:2].upper()
    return _MATRICULE_ROLE_MAP.get(prefix, 'STUDENT')


class RegisterStudentView(APIView):
    """Inscription publique — rôle déduit du préfixe du matricule."""
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        data          = request.data
        username      = data.get('username', '').strip()
        email         = data.get('email', '').strip()
        password      = data.get('password', '')
        first_name    = data.get('first_name', '').strip()
        last_name     = data.get('last_name', '').strip()
        matricule            = data.get('matricule', '').strip()
        annee_formation      = data.get('annee_formation', '').strip()
        niveau_professionnel = data.get('niveau_professionnel', '').strip() or None
        genre                = data.get('genre', '').strip()
        filiere_choisie      = data.get('filiere_choisie', '').strip()

        errors = {}
        if not username:
            errors['username'] = ["Ce champ est requis."]
        elif User.objects.filter(username=username).exists():
            errors['username'] = ["Ce nom d'utilisateur est déjà pris."]

        if not email:
            errors['email'] = ["Ce champ est requis."]
        elif User.objects.filter(email=email).exists():
            errors['email'] = ["Cet email est déjà utilisé."]

        if not password:
            errors['password'] = ["Ce champ est requis."]
        elif len(password) < 8:
            errors['password'] = ["Le mot de passe doit comporter au moins 8 caractères."]

        if not matricule:
            errors['matricule'] = ["Le matricule est requis."]
        else:
            # Vérifier unicité du matricule (User.matricule pour staff, StudentProfile.matricule pour étudiants)
            if User.objects.filter(matricule=matricule).exists():
                errors['matricule'] = ["Ce matricule est déjà utilisé."]

        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)

        role = _detect_role(matricule)

        is_doctor = (niveau_professionnel == 'DOCTORAT')

        user = User.objects.create(
            username=username,
            email=email,
            password=make_password(password),
            first_name=first_name,
            last_name=last_name,
            role=role,
            niveau_professionnel=niveau_professionnel,
            genre=genre,
            is_doctor=is_doctor,
            matricule=matricule,  # stocké sur le User pour tous les rôles
        )

        # Les étudiants ont en plus un StudentProfile
        if role == 'STUDENT':
            from academic.models import StudentProfile
            try:
                StudentProfile.objects.create(
                    user=user,
                    matricule=matricule,
                    annee_formation=annee_formation or None,
                    filiere_choisie=filiere_choisie,
                )
            except Exception:
                user.delete()
                return Response(
                    {'matricule': ["Ce matricule est déjà utilisé."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        return Response(
            {
                'id':         user.id,
                'username':   user.username,
                'email':      user.email,
                'role':       user.role,
                'first_name': user.first_name,
                'last_name':  user.last_name,
            },
            status=status.HTTP_201_CREATED,
        )


class MeView(APIView):
    """Retourne le profil de l'utilisateur connecté."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        return Response({
            'id':                   user.id,
            'username':             user.username,
            'email':                user.email,
            'role':                 user.role,
            'matricule':            user.matricule or '',
            'first_name':           user.first_name,
            'last_name':            user.last_name,
            'genre':                getattr(user, 'genre', ''),
            'niveau_professionnel': getattr(user, 'niveau_professionnel', None),
        })


# ══════════════════════════════════════════════════════════════════════════
# NOTIFICATIONS
# ══════════════════════════════════════════════════════════════════════════

def _serialize_notif(n):
    return {
        'id':           n.id,
        'titre':        n.titre,
        'message':      n.message,
        'type_notif':   n.type_notif,
        'lu':           n.lu,
        'lien':         n.lien,
        'date_creation': n.date_creation.isoformat(),
    }


class NotificationListView(APIView):
    """GET /api/notifications/ — notifications de l'utilisateur connecté."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = Notification.objects.filter(destinataire=request.user).order_by('-date_creation')
        non_lues_only = request.query_params.get('non_lues') == '1'
        if non_lues_only:
            qs = qs.filter(lu=False)
        return Response({
            'count':         qs.count(),
            'non_lues':      Notification.objects.filter(destinataire=request.user, lu=False).count(),
            'notifications': [_serialize_notif(n) for n in qs[:50]],
        })


class NotificationMarkReadView(APIView):
    """POST /api/notifications/<pk>/lire/ — marque une notification comme lue."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        try:
            notif = Notification.objects.get(pk=pk, destinataire=request.user)
        except Notification.DoesNotExist:
            return Response({'detail': 'Introuvable.'}, status=404)
        notif.lu = True
        notif.save()
        return Response(_serialize_notif(notif))


class NotificationMarkAllReadView(APIView):
    """POST /api/notifications/lire-tout/ — marque toutes les notifications comme lues."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        Notification.objects.filter(destinataire=request.user, lu=False).update(lu=True)
        return Response({'detail': 'Toutes les notifications marquées comme lues.'})
