from django.urls import path

from .admin_views import AdminGlobalStatsView, AdminAuditLogsView, AdminUsersListView, AdminCreateUserView, AdminToggleUserView
from .views import (
    AnalyserDocumentView,
    AssignerExaminateurView,
    DecisionDocumentView,
    DirecteursAvecEtudiantsView,
    EtudiantsListView,
    SuiviMemoireView,
    SuiviSoumettreView,
    SuiviRemarquerView,
    SuiviValiderView,
    SuiviResetEtapeView,
    SuiviApercuPdfView,
    SuiviTelechargerWordView,
    SuiviDeposerCorrectionView,
    SuiviCorrectionPdfView,
    DirecteurSuiviListView,
    DirecteurMesEtudiantsView,
    DirecteurPlanningView,
    DirecteursDisponiblesView,
    ExamenNotesEtudiantView,
    ExamenSaisirNotesView,
    MesNotesView,
    RecouvrementPendingView,
    RecouvrementEnvoyerFactureView,
    EtudiantEligibiliteView,
    EtudiantMemoireUploadView,
    EtudiantMemoireVersionsView,
    EtudiantMemoireView,
    EtudiantProfileView,
    EtudiantSoutenanceView,
    FiliereListView,
    HistoriqueDocumentView,
    ListeDocumentsAnalysableView,
    MessageListCreateView,
    MessagesRecusView,
    NoteEtudiantListView,
    AffectationListCreateView,
    AffectationDetailView,
    RattrapageListCreateView,
    RattrapageDetailView,
    RattraapageSoumettreView,
    RattrapageAutorisationView,
    RattrapageValiderPaiementView,
    RendezVousDetailView,
    RendezVousListCreateView,
    SoutenanceAutorisationView,
    ThemeDetailUpdateView,
    ThemeDossiersExamenView,
    ThemeListCreateView,
    ThemeMeView,
    UEManquantesView,
    UEParFiliereView,
    VerifierThemeView,
)

urlpatterns = [
    # ── Thèmes (/api/themes/…) ──────────────────────────────────────────
    path('themes/',                                      ThemeListCreateView.as_view(),       name='theme-list-create'),
    path('themes/me/',                                   ThemeMeView.as_view(),               name='theme-me'),
    path('themes/dossiers_examen/',                      ThemeDossiersExamenView.as_view(),   name='themes-dossiers-examen'),
    path('themes/<int:pk>/',                             ThemeDetailUpdateView.as_view(),     name='theme-detail-update'),
    path('themes/<int:pk>/assigner-examinateur/',        AssignerExaminateurView.as_view(),   name='theme-assigner-examinateur'),
    path('themes/<int:theme_id>/verifier/',              VerifierThemeView.as_view(),         name='theme-verifier'),

    # ── Espace étudiant (/api/etudiant/…) ───────────────────────────────
    path('etudiant/profile/',          EtudiantProfileView.as_view(),        name='etudiant-profile'),
    path('etudiant/eligibilite/',      EtudiantEligibiliteView.as_view(),     name='etudiant-eligibilite'),
    path('etudiant/memoire/',          EtudiantMemoireView.as_view(),         name='etudiant-memoire'),
    path('etudiant/memoire/versions/', EtudiantMemoireVersionsView.as_view(), name='etudiant-memoire-versions'),
    path('etudiant/memoire/upload/',   EtudiantMemoireUploadView.as_view(),   name='etudiant-memoire-upload'),
    path('etudiant/soutenance/',       EtudiantSoutenanceView.as_view(),      name='etudiant-soutenance'),
    path('etudiant/mes-notes/',        MesNotesView.as_view(),                name='etudiant-mes-notes'),

    # ── Filières / UE ────────────────────────────────────────────────────
    path('filieres/',                            FiliereListView.as_view(),    name='filiere-list'),
    path('filieres/<int:filiere_id>/ue/',         UEParFiliereView.as_view(),   name='ue-par-filiere'),

    # ── Liste étudiants (/api/etudiants/) ───────────────────────────────
    path('etudiants/',  EtudiantsListView.as_view(), name='etudiants-list'),

    # ── Notes & UE manquantes (/api/etudiants/<id>/…) ───────────────────
    path('etudiants/<int:etudiant_id>/notes/',        NoteEtudiantListView.as_view(),  name='notes-etudiant'),
    path('etudiants/<int:etudiant_id>/ue-manquantes/', UEManquantesView.as_view(),     name='ue-manquantes'),

    # ── Directeurs (/api/directeurs/…) ──────────────────────────────────
    path('directeurs/',                              DirecteursDisponiblesView.as_view(),     name='directeurs-list'),
    path('directeurs/avec-etudiants/',               DirecteursAvecEtudiantsView.as_view(),   name='directeurs-avec-etudiants'),
    path('etudiants/directeur/mes-etudiants/',       DirecteurMesEtudiantsView.as_view(),     name='directeur-mes-etudiants'),

    # ── Affectations directeur (/api/affectations/…) ────────────────────
    path('affectations/',           AffectationListCreateView.as_view(), name='affectation-list-create'),
    path('affectations/<int:pk>/',  AffectationDetailView.as_view(),     name='affectation-detail'),

    # ── Suivi mémoire par étapes (/api/affectations/<pk>/suivi/) ────────
    path('affectations/<int:pk>/suivi/',                                  SuiviMemoireView.as_view(),   name='suivi-memoire'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/soumettre/',           SuiviSoumettreView.as_view(),        name='suivi-soumettre'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/corriger/',           SuiviRemarquerView.as_view(),        name='suivi-corriger'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/valider/',            SuiviValiderView.as_view(),          name='suivi-valider'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/reset/',              SuiviResetEtapeView.as_view(),       name='suivi-reset'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/apercu/',             SuiviApercuPdfView.as_view(),        name='suivi-apercu'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/telecharger-word/',   SuiviTelechargerWordView.as_view(),  name='suivi-word'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/deposer-correction/', SuiviDeposerCorrectionView.as_view(),name='suivi-deposer-correction'),
    path('affectations/<int:pk>/suivi/<int:etape_id>/correction-pdf/',     SuiviCorrectionPdfView.as_view(),    name='suivi-correction-pdf'),

    # ── Messagerie (/api/affectations/<pk>/messages/) ────────────────────
    path('affectations/<int:pk>/messages/',    MessageListCreateView.as_view(),   name='messages-list-create'),
    path('messages/recus/',                    MessagesRecusView.as_view(),        name='messages-recus'),

    # ── Rendez-vous (/api/affectations/<pk>/rendez-vous/) ────────────────
    path('affectations/<int:pk>/rendez-vous/', RendezVousListCreateView.as_view(), name='rdv-list-create'),
    path('rendez-vous/<int:pk>/',              RendezVousDetailView.as_view(),     name='rdv-detail'),

    # ── Planning directeur (/api/directeur/planning/) ────────────────────
    path('directeur/planning/',  DirecteurPlanningView.as_view(),  name='directeur-planning'),
    path('directeur/suivi-list/', DirecteurSuiviListView.as_view(), name='directeur-suivi-list'),

    # ── Rattrapages (/api/rattrapages/…) ─────────────────────────────────
    path('rattrapages/',                                   RattrapageListCreateView.as_view(),    name='rattrapage-list-create'),
    path('rattrapages/<int:pk>/',                          RattrapageDetailView.as_view(),        name='rattrapage-detail'),
    path('rattrapages/<int:pk>/soumettre-paiement/',       RattraapageSoumettreView.as_view(),    name='rattrapage-soumettre'),
    path('rattrapages/<int:pk>/autoriser/',                RattrapageAutorisationView.as_view(),  name='rattrapage-autoriser'),
    path('rattrapages/<int:pk>/valider-paiement/',         RattrapageValiderPaiementView.as_view(), name='rattrapage-valider-paiement'),

    # ── Autorisation soutenance ──────────────────────────────────────────
    path('soutenance/verifier-autorisation/<int:etudiant_id>/', SoutenanceAutorisationView.as_view(), name='soutenance-autorisation'),

    # ── Analyse plagiat / IA (/api/documents/…) ─────────────────────────
    path('documents/analysables/',           ListeDocumentsAnalysableView.as_view(), name='documents-analysables'),
    path('documents/<int:doc_id>/analyser/',  AnalyserDocumentView.as_view(),  name='document-analyser'),
    path('documents/<int:doc_id>/decision/',  DecisionDocumentView.as_view(),  name='document-decision'),
    path('documents/<int:doc_id>/historique/', HistoriqueDocumentView.as_view(), name='document-historique'),

    # ── Notes & Rattrapages — Service Examen (/api/examen/…) ────────────
    path('examen/etudiants/<int:etudiant_id>/notes/', ExamenNotesEtudiantView.as_view(), name='examen-notes-get'),
    path('examen/etudiants/<int:etudiant_id>/saisir/', ExamenSaisirNotesView.as_view(),   name='examen-notes-post'),

    # ── Facturation Rattrapage — Service Recouvrement ────────────────────
    path('recouvrement/pending/', RecouvrementPendingView.as_view(), name='recouvrement-pending'),
    path('recouvrement/etudiants/<int:etudiant_id>/facturer/', RecouvrementEnvoyerFactureView.as_view(), name='recouvrement-facturer'),

    # ── Admin stats & audit (/api/admin/…) ──────────────────────────────
    path('admin/stats/',                  AdminGlobalStatsView.as_view(),  name='admin-stats'),
    path('admin/audit-logs/',             AdminAuditLogsView.as_view(),    name='admin-audit-logs'),
    path('admin/users/',                  AdminUsersListView.as_view(),    name='admin-users'),
    path('admin/users/create/',           AdminCreateUserView.as_view(),   name='admin-users-create'),
    path('admin/users/<int:pk>/toggle/',  AdminToggleUserView.as_view(),   name='admin-users-toggle'),
]
