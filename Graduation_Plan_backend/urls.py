from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from rest_framework import routers
from rest_framework_simplejwt.views import TokenRefreshView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView

from accounts.views import (
    UserViewSet, MyTokenObtainPairView, RegisterStudentView, MeView,
    NotificationListView, NotificationMarkReadView, NotificationMarkAllReadView,
)
from documents.views import MemoireViewSet
from finance.views import (
    BordereauViewSet,
    TarifScolariteView,
    ScolariteEtudiantListView,
    PaiementScolariteListCreateView,
    EngagementListCreateView,
    EngagementDetailView,
)

router = routers.DefaultRouter()
router.register(r'users', UserViewSet, basename='user')
# router.register(r'themes', ThemeViewSet, basename='theme')
# router.register(r'soutenances', SoutenanceViewSet, basename='soutenance')  # si implémenté plus tard
# router.register(r'salles', SalleViewSet, basename='salle')
router.register(r'bordereaux', BordereauViewSet, basename='bordereau')
router.register(r'memoires', MemoireViewSet, basename='memoire')



urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include(router.urls)),
    path('api/auth/token/', MyTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('api/auth/register/student/', RegisterStudentView.as_view(), name='register-student'),
    path('api/auth/me/', MeView.as_view(), name='current-user'),
    path('api/notifications/',              NotificationListView.as_view(),       name='notification-list'),
    path('api/notifications/lire-tout/',    NotificationMarkAllReadView.as_view(), name='notification-lire-tout'),
    path('api/notifications/<int:pk>/lire/', NotificationMarkReadView.as_view(),   name='notification-lire'),
    path('api/documents/', include('documents.urls')),
    path('api/scheduling/', include('scheduling.urls')),
    path('api/', include('academic.urls')),

    # ── Scolarité ─────────────────────────────────────────────────────────
    path('api/scolarite/tarifs/',              TarifScolariteView.as_view(),           name='scolarite-tarifs'),
    path('api/scolarite/etudiants/',           ScolariteEtudiantListView.as_view(),    name='scolarite-etudiants'),
    path('api/scolarite/paiements/',           PaiementScolariteListCreateView.as_view(), name='scolarite-paiements'),
    path('api/scolarite/engagements/',         EngagementListCreateView.as_view(),     name='scolarite-engagements'),
    path('api/scolarite/engagements/<int:pk>/', EngagementDetailView.as_view(),        name='scolarite-engagement-detail'),
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('swagger/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)







