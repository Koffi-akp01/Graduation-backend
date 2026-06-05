from django.db import models
from django.conf import settings
from academic.models import StudentProfile

class Bordereau(models.Model):
    # On lie le paiement à l'étudiant
    etudiant = models.ForeignKey(
        StudentProfile, 
        on_delete=models.CASCADE, 
        related_name="paiements"
    )
    
    # Références de transaction
    numero_bordereau = models.CharField(max_length=100, unique=True, verbose_name="N° du Bordereau")
    banque = models.CharField(max_length=100, default="CORIS BANK", help_text="Banque de dépôt")
    
    # Montants spécifiques IPNET (Règle 4.4 : 100.000 ou 150.000)
    MONTANT_CHOICES = [
        (100000, '100.000 F (Licence)'),
        (150000, '150.000 F (Master)'),
    ]
    montant = models.IntegerField(choices=MONTANT_CHOICES)
    
    # Preuve numérique
    image_bordereau = models.ImageField(upload_to='paiements/bordereaux/', verbose_name="Scan du bordereau")
    
    # Workflow de validation par le service recouvrement
    est_valide = models.BooleanField(default=False, verbose_name="Paiement Confirmé")
    valide_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        limit_choices_to={'role': 'SERVICE_RECOUVREMENT'}
    )
    
    date_depot = models.DateTimeField(auto_now_add=True)
    date_validation = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Paiement"
        verbose_name_plural = "Paiements"

    def __str__(self):
        status = "Validé" if self.est_valide else "En attente"
        return f"Bordereau {self.numero_bordereau} - {self.etudiant.user.last_name} ({status})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.est_valide:
            self.etudiant.has_paid_fees = True
            self.etudiant.date_paiement = self.date_validation or self.date_depot
            self.etudiant.save()


# ══════════════════════════════════════════════════════════════════════════════
# SCOLARITÉ — tarifs, versements, engagements
# ══════════════════════════════════════════════════════════════════════════════

class TarifScolarite(models.Model):
    """Grille tarifaire par année de formation."""
    ANNEE_CHOICES = [
        ('1', '1ère année'),
        ('2', '2ème année'),
        ('3', '3ème année'),
        ('M1', 'Master 1'),
        ('M2', 'Master 2'),
    ]
    annee       = models.CharField(max_length=5, choices=ANNEE_CHOICES, unique=True)
    scolarite   = models.IntegerField(verbose_name="Frais de scolarité")
    inscription = models.IntegerField(verbose_name="Frais d'inscription")

    @property
    def total(self):
        return self.scolarite + self.inscription

    class Meta:
        ordering = ['annee']
        verbose_name        = "Tarif scolarité"
        verbose_name_plural = "Tarifs scolarité"

    def __str__(self):
        return f"Année {self.annee} — Scolarité: {self.scolarite:,} + Inscription: {self.inscription:,}"


class PaiementScolarite(models.Model):
    """Versement enregistré par le service recouvrement pour un étudiant."""
    MODE_CHOICES = [
        ('ESPECES',  'Espèces'),
        ('VIREMENT', 'Virement bancaire'),
        ('CHEQUE',   'Chèque'),
        ('MOBILE',   'Mobile money'),
    ]
    TYPE_CHOICES = [
        ('SCOLARITE',   'Scolarité'),
        ('INSCRIPTION', 'Inscription'),
        ('PARTIEL',     'Versement partiel'),
        ('SOLDE',       'Solde du compte'),
    ]
    etudiant         = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='paiements_scolarite')
    montant          = models.IntegerField()
    type_paiement    = models.CharField(max_length=15, choices=TYPE_CHOICES, default='PARTIEL')
    mode_paiement    = models.CharField(max_length=15, choices=MODE_CHOICES, default='ESPECES')
    reference        = models.CharField(max_length=100, blank=True, verbose_name="N° de reçu / référence")
    annee_academique = models.CharField(max_length=20, default='2025-2026')
    date_paiement    = models.DateTimeField(auto_now_add=True)
    valide_par       = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='paiements_scolarite_valides',
    )
    remarques        = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-date_paiement']
        verbose_name        = "Paiement scolarité"
        verbose_name_plural = "Paiements scolarité"

    def __str__(self):
        return f"{self.etudiant.matricule} — {self.montant:,} FCFA ({self.type_paiement})"


class EngagementPaiement(models.Model):
    """Plan de paiement échelonné négocié avec un étudiant."""
    FREQUENCE_CHOICES = [
        ('MENSUEL',     'Mensuel'),
        ('BIMESTRIEL',  'Bimestriel'),
        ('TRIMESTRIEL', 'Trimestriel'),
        ('LIBRE',       'Libre (selon disponibilité)'),
    ]
    STATUT_CHOICES = [
        ('ACTIF',     'En cours'),
        ('HONORE',    'Honoré — soldé'),
        ('EN_RETARD', 'En retard'),
        ('ROMPU',     'Rompu'),
    ]
    etudiant         = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='engagements')
    montant_total    = models.IntegerField(verbose_name="Montant total de l'engagement")
    frequence        = models.CharField(max_length=15, choices=FREQUENCE_CHOICES, default='MENSUEL')
    date_debut       = models.DateField()
    date_fin_prevue  = models.DateField(null=True, blank=True)
    annee_academique = models.CharField(max_length=20, default='2025-2026')
    statut           = models.CharField(max_length=15, choices=STATUT_CHOICES, default='ACTIF')
    notes            = models.TextField(blank=True, default='')
    cree_par         = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='engagements_crees',
    )
    date_creation    = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']
        verbose_name        = "Engagement de paiement"
        verbose_name_plural = "Engagements de paiement"

    def __str__(self):
        return f"{self.etudiant.matricule} — Engagement {self.montant_total:,} FCFA ({self.statut})"