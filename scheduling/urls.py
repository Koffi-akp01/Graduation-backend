from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    IndisponibiliteViewSet, EvaluationViewSet, SoutenanceViewSet, SalleViewSet,
    EvenementCalendrierListCreateView, EvenementCalendrierDetailView,
)

router = DefaultRouter()
router.register(r'indisponibilites', IndisponibiliteViewSet)
router.register(r'evaluations', EvaluationViewSet)
router.register(r'soutenances', SoutenanceViewSet, basename='soutenance')
router.register(r'salles', SalleViewSet, basename='salle')

urlpatterns = [
    path('', include(router.urls)),
    path('evenements/',          EvenementCalendrierListCreateView.as_view(), name='evenement-list-create'),
    path('evenements/<int:pk>/', EvenementCalendrierDetailView.as_view(),     name='evenement-detail'),
]