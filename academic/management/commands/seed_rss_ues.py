from django.core.management.base import BaseCommand
from academic.models import Filiere, UniteEnseignement

RSS_UES = [
    # (code_ue, libelle, semestre, credits, est_informatique)
    # ── Semestre 1 ──────────────────────────────────────────────────────
    ('CSC 241',  "Algorithmes & Programmation Structurée avec Python I",                      1, 6, True),
    ('MGT 101',  "Anglais Technique I",                                                        1, 3, False),
    ('NET 311',  "Architecture des Ordinateurs & Systèmes d'Exploitation",                    1, 6, True),
    ('MAT 150',  "Calculus I",                                                                 1, 3, False),
    ('MGT 102',  "Économie Générale",                                                          1, 3, False),
    ('IT 263',   "Introduction aux Réseaux (CCNA PART I)",                                    1, 6, True),
    ('IT 130',   "Introduction aux Technologies Web (HTML, CSS, JavaScript)",                 1, 4, True),
    ('MAT 140',  "Logique & Mathématiques Discrètes I",                                       1, 3, False),
    ('NET 302',  "Maintenance des Postes de Travail I (MD-100)",                              1, 6, True),
    ('WRD 103',  "Techniques d'Expressions Écrites et Orales",                                1, 3, False),
    # ── Semestre 2 ──────────────────────────────────────────────────────
    ('CSC 242',  "Algorithmes & Programmation Structurée avec Python II",                     2, 6, True),
    ('MGT 110',  "Anglais Technique II",                                                       2, 3, False),
    ('ACC 101',  "Comptabilité Générale",                                                      2, 3, False),
    ('MGT 103',  "Droit Général",                                                              2, 3, False),
    ('NET 363',  "Interconnexion des Réseaux (CCNA PART II)",                                 2, 6, True),
    ('IT 240',   "Introduction aux Bases de Données – UML/SQL",                               2, 6, True),
    ('MAT 141',  "Logique & Mathématiques Discrètes II",                                      2, 3, False),
    ('NET 303',  "Maintenance des Postes de Travail II",                                      2, 6, True),
    ('IT 223',   "Probabilités & Statistiques Descriptives",                                  2, 3, False),
    # ── Semestre 3 ──────────────────────────────────────────────────────
    ('RH-124',   "Administration des Systèmes Linux I",                                       3, 6, True),
    ('ORGC 201', "Communication Professionnelle & Marketing",                                  3, 3, False),
    ('CSC 233',  "Cryptographie et Sécurité Informatique",                                    3, 6, True),
    ('CSEC 340', "Introduction à la CyberSécurité",                                           3, 6, True),
    ('AZ-900',   "Microsoft Certified Azure Fundamentals",                                    3, 4, True),
    ('NET 362',  "Principes de Transmission des Données",                                     3, 6, True),
    ('PPE-300',  "Projet Professionnel Étudiant I",                                           3, 4, False),
    ('NET 365',  "Réseaux TCP/IP et Mobilité",                                                3, 6, True),
    ('NET 364',  "Technologies Voix sur IP",                                                  3, 6, True),
    # ── Semestre 4 ──────────────────────────────────────────────────────
    ('NET 384',  "Administration Réseaux & Scripting",                                        4, 6, True),
    ('NET 379',  "Conception et Implémentation d'un Réseau Sécurisé",                         4, 6, True),
    ('MGT 201',  "Développement Personnel",                                                   4, 3, False),
    ('NET 377',  "Fondamentaux de la Sécurité Réseau (Cisco CyberOps Associate)",            4, 6, True),
    ('MGT 202',  "Micro Économie",                                                            4, 3, False),
    ('AZ-104',   "Microsoft Certified Azure Administrator",                                   4, 6, True),
    ('NET 366',  "Network Project 1 : VoIP Elastix (ECT)",                                   4, 4, True),
    ('PPE-301',  "Projet Professionnel Étudiant II",                                          4, 4, False),
    ('NET 375',  "Protocoles Réseaux Avancés",                                                4, 6, True),
    ('CSEC 378', "Sécurisation des Postes de Travail",                                        4, 6, True),
    # ── Semestre 5 ──────────────────────────────────────────────────────
    ('RH-134',   "Administration des Systèmes Linux II",                                      5, 6, True),
    ('FIN 290',  "Finances pour Managers Non-Financiers",                                     5, 3, False),
    ('CAPM',     "Formation & Certification CAPM (Management de Projets)",                    5, 6, False),
    ('CSEC 394', "Ingénierie de la Sécurité des Systèmes d'Information I",                   5, 6, True),
    ('AZ-500',   "Microsoft Certified Azure Security Technologies",                           5, 6, True),
    ('NET 371',  "Réseaux Mobiles & Réseaux Sans Fil",                                       5, 6, True),
    ('NET 378',  "Technologies Data Center",                                                  5, 6, True),
    ('NET 372',  "Technologies des Réseaux d'Accès",                                          5, 6, True),
    # ── Semestre 6 ──────────────────────────────────────────────────────
    ('CSEC 395', "Ingénierie de la Sécurité des Systèmes d'Information II",                  6, 6, True),
    ('VCA-DBT',  "VMware Certified Associate – Data Center Virtualization",                   6, 6, True),
    ('DEN',      "Entrepreneuriat Numérique",                                                 6, 3, False),
]


class Command(BaseCommand):
    help = "Crée la filière RSS et charge ses 49 UEs"

    def handle(self, *args, **options):
        filiere, created = Filiere.objects.get_or_create(
            code='RSS',
            defaults={
                'nom':    'Réseaux, Systèmes et Sécurité',
                'niveau': 'LICENCE',
            },
        )
        verb = "créée" if created else "déjà existante"
        self.stdout.write(f"Filière RSS {verb} (id={filiere.id})")

        created_count = 0
        updated_count = 0
        for code, libelle, semestre, credits, est_info in RSS_UES:
            ue, was_created = UniteEnseignement.objects.update_or_create(
                filiere=filiere,
                code_ue=code,
                defaults={
                    'libelle':          libelle,
                    'semestre':         semestre,
                    'credits_ects':     credits,
                    'est_informatique': est_info,
                },
            )
            if was_created:
                created_count += 1
            else:
                updated_count += 1

        self.stdout.write(self.style.SUCCESS(
            f"Terminé — {created_count} UEs créées, {updated_count} mises à jour."
        ))
