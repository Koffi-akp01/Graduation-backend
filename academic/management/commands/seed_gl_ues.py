from django.core.management.base import BaseCommand
from academic.models import Filiere, UniteEnseignement

GL_UES = [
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
    ('MAT 151',  "Calculus II",                                                                3, 3, False),
    ('ORGC 201', "Communication Professionnelle & Marketing",                                  3, 3, False),
    ('IT 231',   "Développement Web I (PHP / Symfony ou Ruby on Rails)",                      3, 6, True),
    ('IT 211',   "Introduction au Développement des Applications/Python",                     3, 6, True),
    ('ECT 360',  "Introduction à XML",                                                         3, 4, True),
    ('PPE-300',  "Projet Professionnel Étudiant I",                                           3, 4, False),
    ('NET 365',  "Réseaux TCP/IP et Mobilité",                                                3, 6, True),
    ('CSC 300',  "Structure des Données avec Java I",                                         3, 6, True),
    ('IT 373',   "System Concepts",                                                            3, 4, True),
    # ── Semestre 4 ──────────────────────────────────────────────────────
    ('ECT 330',  "Développement Avancé d'Applications Internet",                              4, 6, True),
    ('MGT 201',  "Développement Personnel",                                                   4, 3, False),
    ('IT 232',   "Développement Web II",                                                       4, 6, True),
    ('CSC 299',  "Lab en Informatique Appliquée (Langages, API, etc.)",                       4, 4, True),
    ('MGT 202',  "Micro Économie",                                                            4, 3, False),
    ('CSC 373',  "Programmation Systèmes I",                                                  4, 6, True),
    ('PPE-301',  "Projet Professionnel Étudiant II",                                          4, 4, False),
    ('CSC 301',  "Structure des Données avec Java II",                                        4, 6, True),
    ('IT 320',   "Système de Gestion de Contenu (CMS)",                                      4, 4, True),
    # ── Semestre 5 ──────────────────────────────────────────────────────
    ('CSC 360',  "Architecture & Développement de l'Interface Utilisateur",                   5, 6, True),
    ('CSC 355',  "DataBase Systems",                                                           5, 6, True),
    ('SE 350',   "Développement d'Applications avec la Programmation Orientée Objet",        5, 6, True),
    ('SE 352',   "Développement d'Applications de Classe Entreprise avec la POO",            5, 6, True),
    ('CAPM',     "Formation & Certification CAPM (Management de Projets)",                    5, 6, False),
    ('CSC 372',  "Mobile Application Development for Android",                                5, 6, True),
    ('CSC 374',  "Programmation Systèmes II",                                                 5, 6, True),
    ('CSC 376',  "Systèmes Répartis",                                                         5, 6, True),
    # ── Semestre 6 ──────────────────────────────────────────────────────
    ('CSC 321',  "Conception et Analyse des Algorithmes",                                     6, 6, True),
    ('CSC 394',  "Management des Projets d'Ingénierie Logicielle",                           6, 6, True),
    ('DEN',      "Entrepreneuriat Numérique",                                                 6, 3, False),
    ('OCAJP',    "Oracle Certified Associate Java SE Programmer",                             6, 6, True),
]


class Command(BaseCommand):
    help = "Crée la filière Génie Logiciel et charge ses 49 UEs"

    def handle(self, *args, **options):
        filiere, created = Filiere.objects.get_or_create(
            code='GL',
            defaults={
                'nom':    'Génie Logiciel',
                'niveau': 'LICENCE',
            },
        )
        verb = "créée" if created else "déjà existante"
        self.stdout.write(f"Filière GL {verb} (id={filiere.id})")

        created_count = 0
        updated_count = 0
        for code, libelle, semestre, credits, est_info in GL_UES:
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
