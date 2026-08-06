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
    SignerNumeriqueView,
    ValiderServiceExamenView,
    VerifierCodePVView,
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
    path('archives/verifier/<str:code>/',          VerifierCodePVView.as_view(),        name='archive-verifier-code'),
    path('archives/<int:arch_id>/',                DetailArchiveView.as_view(),          name='archive-detail'),
    path('archives/<int:arch_id>/signer/',         SignerPVView.as_view(),              name='archive-signer'),
    path('archives/<int:arch_id>/signer-numerique/', SignerNumeriqueView.as_view(),      name='archive-signer-numerique'),
    path('archives/<int:arch_id>/valider-examen/',   ValiderServiceExamenView.as_view(), name='archive-valider-examen'),

    # ── Annotations ───────────────────────────────────────────────────────
    path('<int:doc_id>/annotations/',  AnnotationListCreateView.as_view(), name='annotation-list-create'),
    path('annotations/<int:pk>/',      AnnotationDetailView.as_view(),     name='annotation-detail'),
]