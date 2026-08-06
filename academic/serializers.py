from rest_framework import serializers
from .models import (
    ThemeSoutenance, StudentProfile,
    AffectationDirecteur, NoteEtudiant, Rattrapage, UniteEnseignement, Filiere,
    Message, RendezVous,
)


class ThemeSoutenanceSerializer(serializers.ModelSerializer):
    etudiant_nom       = serializers.SerializerMethodField(read_only=True)
    etudiant_matricule = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ThemeSoutenance
        fields = [
            'id', 'titre', 'description', 'domaine',
            'statut', 'etudiant_nom', 'etudiant_matricule',
            'remarques_examinateur', 'date_soumission',
        ]
        read_only_fields = [
            'id', 'statut', 'etudiant_nom', 'etudiant_matricule',
            'remarques_examinateur', 'date_soumission',
        ]

    def get_etudiant_nom(self, obj):
        u = obj.etudiant.user
        return f"{u.first_name} {u.last_name}".strip() or u.username

    def get_etudiant_matricule(self, obj):
        return obj.etudiant.matricule or ''


class StudentProfileSerializer(serializers.ModelSerializer):
    nom               = serializers.CharField(source='user.last_name', read_only=True)
    prenom            = serializers.CharField(source='user.first_name', read_only=True)
    email             = serializers.EmailField(source='user.email', read_only=True)
    niveau            = serializers.SerializerMethodField()
    filiere           = serializers.SerializerMethodField()
    current_phase     = serializers.SerializerMethodField()
    ue_validees_count = serializers.SerializerMethodField()
    ue_total          = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = [
            'id', 'nom', 'prenom', 'email', 'matricule',
            'filiere', 'niveau', 'has_paid_fees', 'current_phase',
            'ue_validees_count', 'ue_total',
        ]

    # Raccourcis directs acceptés dans annee_formation
    _NIVEAU_SHORTCUTS = {
        'L1': 'Licence 1', 'L2': 'Licence 2', 'L3': 'Licence 3',
        'M1': 'Master 1',  'M2': 'Master 2',
    }

    def get_niveau(self, obj):
        if obj.annee_formation:
            # Raccourci direct : "L3", "M1", etc.
            shortcut = self._NIVEAU_SHORTCUTS.get(obj.annee_formation.strip().upper())
            if shortcut:
                return shortcut
            # Format année : "2023-2024"
            try:
                start_year = int(obj.annee_formation.split('-')[0])
                from datetime import date
                today = date.today()
                current_start = today.year if today.month >= 9 else today.year - 1
                year_number = (current_start - start_year) + 1
                labels = {1: 'Licence 1', 2: 'Licence 2', 3: 'Licence 3',
                          4: 'Master 1',  5: 'Master 2'}
                return labels.get(year_number, f'Année {year_number}')
            except (ValueError, IndexError):
                pass
        if obj.filiere:
            return obj.filiere.get_niveau_display()
        return 'Licence 3'  # défaut : tous les étudiants actuels sont L3

    def get_filiere(self, obj):
        if obj.filiere:
            return f"{obj.filiere.code} — {obj.filiere.get_niveau_display()}"
        if obj.filiere_choisie:
            return obj.get_filiere_choisie_display()
        return ''

    def get_ue_validees_count(self, obj):
        return NoteEtudiant.objects.filter(etudiant=obj, statut='VALIDE').count()

    def get_ue_total(self, obj):
        return NoteEtudiant.objects.filter(etudiant=obj).count()

    def get_current_phase(self, obj):
        """Phase 1-11 selon l'avancement du dossier."""
        from documents.models import Document
        from .models import AffectationDirecteur
        theme = ThemeSoutenance.objects.filter(etudiant=obj).order_by('-date_soumission').first()
        if not theme:
            return 1
        if theme.statut in ('PENDING', 'REJECTED'):
            return 2
        # theme VALIDATED — phase 3 minimum
        has_directeur = AffectationDirecteur.objects.filter(
            etudiant=obj, statut='ACCEPTE'
        ).exists()
        if not has_directeur:
            return 3
        # directeur affecté — phase 4 minimum
        docs = Document.objects.filter(etudiant=obj, type_document='memoire')
        if not docs.exists():
            return 4
        last_doc = docs.order_by('-version').first()
        if last_doc.est_valide:
            return 7  # mémoire validé  → jalon 4 (phase >= 7)
        return 6      # mémoire déposé  → jalon 3 (phase >= 6)


# ══════════════════════════════════════════════════════════════════════════
# FILIÈRE / UE
# ══════════════════════════════════════════════════════════════════════════

class FiliereSerializer(serializers.ModelSerializer):
    class Meta:
        model = Filiere
        fields = ['id', 'nom', 'code', 'niveau']


class UniteEnseignementSerializer(serializers.ModelSerializer):
    class Meta:
        model = UniteEnseignement
        fields = ['id', 'code_ue', 'libelle', 'credits_ects', 'filiere']


# ══════════════════════════════════════════════════════════════════════════
# AFFECTATION DIRECTEUR
# ══════════════════════════════════════════════════════════════════════════

class AffectationDirecteurSerializer(serializers.ModelSerializer):
    etudiant_nom   = serializers.SerializerMethodField(read_only=True)
    directeur_nom  = serializers.SerializerMethodField(read_only=True)
    decide_par_nom = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model  = AffectationDirecteur
        fields = [
            'id', 'etudiant', 'directeur', 'statut',
            'date_demande', 'date_decision', 'decide_par', 'motif_refus',
            'motif_reattribution',
            'etudiant_nom', 'directeur_nom', 'decide_par_nom',
        ]
        read_only_fields = ['id', 'etudiant', 'statut', 'date_demande', 'date_decision', 'decide_par']

    def get_etudiant_nom(self, obj):
        u = obj.etudiant.user
        return f"{u.first_name} {u.last_name}".strip() or u.username

    def get_directeur_nom(self, obj):
        return obj.directeur.get_full_name()

    def get_decide_par_nom(self, obj):
        return obj.decide_par.get_full_name() if obj.decide_par else None


# ══════════════════════════════════════════════════════════════════════════
# MESSAGERIE
# ══════════════════════════════════════════════════════════════════════════

class MessageSerializer(serializers.ModelSerializer):
    expediteur_nom = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model  = Message
        fields = ['id', 'affectation', 'expediteur', 'expediteur_nom', 'contenu', 'date_envoi', 'lu']
        read_only_fields = ['id', 'affectation', 'expediteur', 'date_envoi', 'lu', 'expediteur_nom']

    def get_expediteur_nom(self, obj):
        return obj.expediteur.get_full_name() or obj.expediteur.username


# ══════════════════════════════════════════════════════════════════════════
# RENDEZ-VOUS
# ══════════════════════════════════════════════════════════════════════════

class RendezVousSerializer(serializers.ModelSerializer):
    etudiant_nom  = serializers.SerializerMethodField(read_only=True)
    directeur_nom = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model  = RendezVous
        fields = [
            'id', 'affectation', 'date_heure', 'lieu', 'description',
            'statut', 'propose_par', 'rappel_1h_envoye', 'rappel_30min_envoye',
            'date_creation', 'etudiant_nom', 'directeur_nom',
        ]
        read_only_fields = [
            'id', 'affectation', 'statut', 'propose_par',
            'rappel_1h_envoye', 'rappel_30min_envoye', 'date_creation',
            'etudiant_nom', 'directeur_nom',
        ]

    def get_etudiant_nom(self, obj):
        u = obj.affectation.etudiant.user
        return u.get_full_name() or u.username

    def get_directeur_nom(self, obj):
        d = obj.affectation.directeur
        return d.get_full_name() or d.username


# ══════════════════════════════════════════════════════════════════════════
# NOTE ÉTUDIANT
# ══════════════════════════════════════════════════════════════════════════

class NoteEtudiantSerializer(serializers.ModelSerializer):
    ue_code    = serializers.CharField(source='ue.code_ue',  read_only=True)
    ue_libelle = serializers.CharField(source='ue.libelle',  read_only=True)

    class Meta:
        model  = NoteEtudiant
        fields = ['id', 'etudiant', 'ue', 'ue_code', 'ue_libelle', 'note', 'statut', 'annee_academique']
        read_only_fields = ['id', 'etudiant', 'statut', 'ue_code', 'ue_libelle']


# ══════════════════════════════════════════════════════════════════════════
# RATTRAPAGE
# ══════════════════════════════════════════════════════════════════════════

class RattrapageSerializer(serializers.ModelSerializer):
    etudiant_nom        = serializers.SerializerMethodField(read_only=True)
    ue_code             = serializers.CharField(source='ue.code_ue',          read_only=True)
    ue_libelle          = serializers.CharField(source='ue.libelle',           read_only=True)
    ue_credits          = serializers.IntegerField(source='ue.credits_ects',   read_only=True)
    ue_est_informatique = serializers.BooleanField(source='ue.est_informatique', read_only=True)
    ue_tarif            = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model  = Rattrapage
        fields = [
            'id', 'etudiant', 'etudiant_nom',
            'ue', 'ue_code', 'ue_libelle', 'ue_credits', 'ue_est_informatique', 'ue_tarif',
            'date', 'salle', 'statut', 'frais', 'facture_envoyee',
            'preuve_paiement', 'valide_par_recouvrement', 'note_obtenue', 'date_creation',
        ]
        read_only_fields = [
            'id', 'statut', 'valide_par_recouvrement', 'note_obtenue',
            'date_creation', 'etudiant_nom',
            'ue_code', 'ue_libelle', 'ue_credits', 'ue_est_informatique', 'ue_tarif',
            'facture_envoyee',
        ]

    def get_etudiant_nom(self, obj):
        u = obj.etudiant.user
        return f"{u.first_name} {u.last_name}".strip() or u.username

    def get_ue_tarif(self, obj):
        return 8000 if obj.ue.est_informatique else 5000
