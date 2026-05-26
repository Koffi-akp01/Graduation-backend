from django.db import models
from django.conf import settings
from academic.models import StudentProfile
from scheduling.models import Soutenance

def student_directory_path(instance, filename):
    # Les fichiers seront stockés dans : media/memoires/etudiant_<id>/<filename>
    return f'memoires/student_{instance.etudiant.id}/{filename}'

class Memoire(models.Model):
    etudiant = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name="documents_memoire")
    titre_final = models.CharField(max_length=255)
    
    # Dépôt multiple (Règle g du cahier des charges)
    fichier_pdf = models.FileField(upload_to=student_directory_path, verbose_name="Version PDF (Immuable)")
    fichier_word = models.FileField(upload_to=student_directory_path, verbose_name="Version Word (Anti-plagiat)")
    support_presentation = models.FileField(upload_to=student_directory_path, verbose_name="Support PowerPoint", null=True, blank=True)
    
    # Contrôles de validation (Règle 7 & 8)
    est_valide_par_directeur = models.BooleanField(default=False, verbose_name="Quitus du Directeur")
    verifie_anti_plagiat = models.BooleanField(default=False, verbose_name="Vérification Plagiat/IA")
    score_similarite = models.FloatField(default=0.0, help_text="Pourcentage de similarité détecté")
    
    nb_pages = models.IntegerField(verbose_name="Nombre de pages", help_text="Licence: max 90, Master: 100-120")
    date_depot = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Mémoire de {self.etudiant.user.last_name} ({self.date_depot.strftime('%d/%m/%Y')})"

class ProcesVerbal(models.Model):
    soutenance = models.OneToOneField(Soutenance, on_delete=models.CASCADE, related_name="pv_officiel")
    
    # Génération et Archivage (Règle h)
    fichier_pv = models.FileField(upload_to='pvs/%Y/%m/', null=True, blank=True)
    code_archive = models.CharField(max_length=50, unique=True, verbose_name="Code d'archivage bibliothèque")
    
    # Signature électronique (Simulation de la Règle 8)
    signe_par_president = models.BooleanField(default=False)
    signe_par_examinateur = models.BooleanField(default=False)
    signe_par_directeur = models.BooleanField(default=False)
    
    date_generation = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Procès-Verbal"
        verbose_name_plural = "Procès-Verbaux"

    def __str__(self):
        return f"PV - {self.soutenance.etudiant.user.last_name} - {self.soutenance.session}"

class Attestation(models.Model):
    TYPE_CHOICES = [('DEPOT', 'Attestation de Dépôt'), ('RECURRENCE', 'Attestation de Réussite')]
    etudiant = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    type_document = models.CharField(max_length=20, choices=TYPE_CHOICES)
    fichier_genere = models.FileField(upload_to='attestations/')
    date_emission = models.DateField(auto_now_add=True)


class Document(models.Model):
    TYPE_CHOICES = [
        ('memoire', 'Mémoire'),
        ('pv', 'Procès-verbal'),
        ('attestation', 'Attestation'),
    ]
    
    etudiant = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='documents')
    type_document = models.CharField(max_length=20, choices=TYPE_CHOICES)
    fichier = models.FileField(upload_to='documents/%Y/%m/%d/')
    version = models.IntegerField(default=1)
    est_valide = models.BooleanField(default=False)
    est_rejete = models.BooleanField(default=False)
    motif_rejet = models.TextField(blank=True, null=True)
    commentaire = models.TextField(blank=True, null=True)
    date_upload = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)
    
    class Meta:
        unique_together = ['etudiant', 'type_document', 'version']
        ordering = ['-date_upload']
    
    def __str__(self):
        return f"{self.get_type_document_display()} v{self.version} - {self.etudiant.matricule}"
    
    def save(self, *args, **kwargs):
        if not self.pk:
            last_doc = Document.objects.filter(
                etudiant=self.etudiant,
                type_document=self.type_document
            ).order_by('-version').first()
            
            if last_doc:
                self.version = last_doc.version + 1
            else:
                self.version = 1
        
        super().save(*args, **kwargs)
    
    def valider(self, commentaire=None):
        self.est_valide = True
        if commentaire:
            self.commentaire = commentaire
        self.save()
    
    @property
    def est_derniere_version(self):
        dernier = Document.objects.filter(
            etudiant=self.etudiant,
            type_document=self.type_document
        ).order_by('-version').first()
        return self.id == dernier.id if dernier else True
    
def _gen_code_archive():
    """Génère un code unique ARCH-YYYY-NNNN."""
    from django.utils import timezone
    year = timezone.now().year
    last = ArchiveDossier.objects.filter(code_archive__startswith=f'ARCH-{year}-').count()
    return f'ARCH-{year}-{last + 1:04d}'


class ArchiveDossier(models.Model):
    STATUT_CHOICES = [
        ('EN_ATTENTE',  'En attente de signatures'),
        ('PV_PARTIEL',  'PV partiellement signé'),
        ('ARCHIVE',     'Archivé — dossier clos'),
    ]

    etudiant      = models.OneToOneField(
        StudentProfile, on_delete=models.PROTECT, related_name='archive_dossier'
    )
    code_archive  = models.CharField(max_length=30, unique=True, verbose_name="Code d'archive")

    # Documents finaux
    memoire_final = models.ForeignKey(
        Document, on_delete=models.PROTECT,
        null=True, blank=True, related_name='archives'
    )
    pv_fichier    = models.FileField(upload_to='archives/pvs/%Y/%m/', null=True, blank=True,
                                     verbose_name="PV signé (PDF)")

    # Signatures du PV
    pv_signe_president   = models.BooleanField(default=False, verbose_name="Signé — Président jury")
    pv_signe_examinateur = models.BooleanField(default=False, verbose_name="Signé — Examinateur")
    pv_signe_directeur   = models.BooleanField(default=False, verbose_name="Signé — Directeur mémoire")

    # Résultats soutenance
    note_finale = models.FloatField(null=True, blank=True)
    mention     = models.CharField(max_length=50, blank=True)

    statut      = models.CharField(max_length=20, choices=STATUT_CHOICES, default='EN_ATTENTE')
    commentaire = models.TextField(blank=True, null=True)

    archive_par    = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='archives_creees'
    )
    date_archivage = models.DateTimeField(auto_now_add=True)
    date_cloture   = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name        = "Archive Dossier"
        verbose_name_plural = "Archives Dossiers"
        ordering            = ['-date_archivage']

    def _update_statut(self):
        sigs = [self.pv_signe_president, self.pv_signe_examinateur, self.pv_signe_directeur]
        if all(sigs):
            self.statut = 'ARCHIVE'
            if not self.date_cloture:
                from django.utils import timezone
                self.date_cloture = timezone.now()
        elif any(sigs):
            self.statut = 'PV_PARTIEL'
        else:
            self.statut = 'EN_ATTENTE'

    def save(self, *args, **kwargs):
        if not self.code_archive:
            self.code_archive = _gen_code_archive()
        self._update_statut()
        super().save(*args, **kwargs)

    @property
    def nb_signatures(self):
        return sum([self.pv_signe_president, self.pv_signe_examinateur, self.pv_signe_directeur])

    def __str__(self):
        return f"[{self.code_archive}] {self.etudiant.user.get_full_name()}"


class LogEntry(models.Model):
    ACTION_CHOICES = [
        ('CREATE',   'Création'),
        ('UPDATE',   'Modification'),
        ('DELETE',   'Suppression'),
        ('UPLOAD',   'Upload'),
        ('VALIDATE', 'Validation'),
        ('VALIDER',  'Validation document'),
        ('REJETER',  'Rejet document'),
        ('ANALYSE',  'Analyse'),
        ('ARCHIVE',  'Archivage'),
        ('BLOCK',    'Blocage'),
    ]
    
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True,
        related_name='documents_log_entries'  # ← Ajoute ceci
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    objet_type = models.CharField(max_length=100)
    objet_id = models.IntegerField()
    details = models.JSONField(default=dict)
    date_heure = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-date_heure']
        db_table = 'documents_log_entry'  # ← Nom de table unique
    
    def __str__(self):
        return f"{self.date_heure} - {self.utilisateur} - {self.action}"


# ══════════════════════════════════════════════════════════════════════════
# ANNOTATIONS INLINE SUR DOCUMENT
# ══════════════════════════════════════════════════════════════════════════

class AnnotationDocument(models.Model):
    document   = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='annotations')
    annotateur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='annotations_posees'
    )
    page       = models.IntegerField(default=1, verbose_name="Numéro de page")
    x_pct      = models.FloatField(help_text="Position X en % de la largeur (0-100)")
    y_pct      = models.FloatField(help_text="Position Y en % de la hauteur (0-100)")
    texte      = models.TextField()
    couleur    = models.CharField(max_length=7, default='#FF0000')
    est_resolu = models.BooleanField(default=False)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering            = ['page', 'y_pct']
        verbose_name        = "Annotation Document"
        verbose_name_plural = "Annotations Documents"

    def __str__(self):
        return f"Annot. p.{self.page} [{self.annotateur.username}] — {self.texte[:40]}"