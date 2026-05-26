from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    MemoireViewSet,
    UploadMemoireView,
    VerifierMemoireView,
    ListeArchivesView,
    CreerArchiveView,
    DetailArchiveView,
    SignerPVView,
    EtudiantsSansArchiveView,
    AnnotationListCreateView,
    AnnotationDetailView,
)

router = DefaultRouter()
router.register('memoires', MemoireViewSet, basename='memoire')

urlpatterns = [
    path('', include(router.urls)),
    path('upload/', UploadMemoireView.as_view(), name='upload-document'),
    path('memoires/<int:memoire_id>/verifier/', VerifierMemoireView.as_view(), name='verifier-memoire'),

    # ── Archives ──────────────────────────────────────────────────────────
    path('archives/',                              ListeArchivesView.as_view(),         name='archive-liste'),
    path('archives/creer/',                        CreerArchiveView.as_view(),           name='archive-creer'),
    path('archives/etudiants-disponibles/',        EtudiantsSansArchiveView.as_view(),  name='archive-etudiants-dispo'),
    path('archives/<int:arch_id>/',                DetailArchiveView.as_view(),          name='archive-detail'),
    path('archives/<int:arch_id>/signer/',         SignerPVView.as_view(),              name='archive-signer'),

    # ── Annotations ───────────────────────────────────────────────────────
    path('<int:doc_id>/annotations/',  AnnotationListCreateView.as_view(), name='annotation-list-create'),
    path('annotations/<int:pk>/',      AnnotationDetailView.as_view(),     name='annotation-detail'),
]