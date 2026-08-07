# Déploiement — VM Ubuntu locale

Guide pas à pas pour faire tourner Graduation Plan (Django + Angular) sur une VM
Ubuntu (VirtualBox/VMware), accessible depuis le réseau local. Tout se passe en
HTTP simple (pas de certificat TLS) — adapté à un usage local/démo.

Remplacer partout `192.168.1.50` par l'IP réelle de ta VM (`ip a` une fois
dedans) et `~/Koffi-akp01` par ton propre nom d'utilisateur GitHub si besoin.

---

## 0. Prérequis sur la VM

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip \
    postgresql postgresql-contrib \
    nginx git curl build-essential libpq-dev
```

Node.js (pour builder Angular) :

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
node -v   # doit afficher v20.x
```

---

## 1. Récupérer le code

```bash
sudo mkdir -p /opt/graduation-plan
sudo chown $USER:$USER /opt/graduation-plan
cd /opt/graduation-plan

git clone https://github.com/Koffi-akp01/Graduation-backend.git backend
git clone https://github.com/Koffi-akp01/Graduation-frontend.git frontend-src
```

---

## 2. Base de données PostgreSQL

```bash
sudo -u postgres psql <<'EOF'
CREATE DATABASE graduation_plan_db;
CREATE USER graduation_plan_user WITH PASSWORD 'change-moi';
ALTER ROLE graduation_plan_user SET client_encoding TO 'utf8';
GRANT ALL PRIVILEGES ON DATABASE graduation_plan_db TO graduation_plan_user;
\c graduation_plan_db
GRANT ALL ON SCHEMA public TO graduation_plan_user;
EOF
```

Utilise le même mot de passe que dans le `.env` à l'étape suivante.

---

## 3. Backend Django

```bash
cd /opt/graduation-plan/backend
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Config `.env` (copier le modèle puis éditer) :

```bash
cp deploy/.env.example .env
nano .env
```

Renseigner : `DJANGO_SECRET_KEY` (générer avec la commande ci-dessous),
`DJANGO_ALLOWED_HOSTS` / `DJANGO_CORS_ORIGINS` avec l'IP réelle de la VM, et le
mot de passe Postgres choisi à l'étape 2.

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Migrations + fichiers statiques :

```bash
export DJANGO_SETTINGS_MODULE=Graduation_Plan_backend.settings_production
set -a; source .env; set +a

python manage.py migrate
python manage.py collectstatic --noinput
mkdir -p logs media
```

Recréer les comptes administrateurs (la base Postgres démarre vide — les
comptes créés en local sur SQLite ne sont pas transférés automatiquement) :

```bash
python manage.py shell -c "
from accounts.models import User
def create_admin(username, email, first, last, password):
    if User.objects.filter(username=username).exists():
        print('déjà présent:', username); return
    u = User.objects.create_user(username=username, email=email, password=password,
        first_name=first, last_name=last, role='SYSADMIN', is_staff=True, is_superuser=True)
    print('créé:', u.username)
create_admin('k.penuel', 'koffi.penuel@ipnetinstitute.com', 'Koffi', 'Penuel', 'Penuel01')
create_admin('g.reine',  'gnimdou.reine@ipnetinstitute.com', 'Gnimdou', 'Reine', 'Penuel01')
"
```

*(Si tu as des données réelles côté SQLite à conserver — étudiants, thèmes,
paiements — dis-le-moi, on fera un export/import dédié plutôt que de repartir
d'une base vide.)*

---

## 4. gunicorn (service système)

```bash
sudo cp deploy/graduationplan-backend.service /etc/systemd/system/
sudo nano /etc/systemd/system/graduationplan-backend.service
# vérifier que WorkingDirectory / ExecStart / EnvironmentFile pointent bien
# vers /opt/graduation-plan/backend

sudo systemctl daemon-reload
sudo systemctl enable --now graduationplan-backend
sudo systemctl status graduationplan-backend   # doit afficher "active (running)"
```

---

## 5. Frontend Angular

```bash
cd /opt/graduation-plan/frontend-src
npm install
npx ng build --configuration production
```

Le build sort dans `dist/Graduation_Plan_frontend/browser/` — nginx doit
pointer dessus (déjà configuré dans le fichier fourni) :

```bash
sudo mkdir -p /opt/graduation-plan/frontend
sudo cp -r dist/Graduation_Plan_frontend/browser /opt/graduation-plan/frontend/
```

---

## 6. nginx

```bash
sudo cp /opt/graduation-plan/backend/deploy/nginx-graduationplan.conf \
    /etc/nginx/sites-available/graduationplan
sudo nano /etc/nginx/sites-available/graduationplan
# remplacer 192.168.1.50 par l'IP réelle de la VM

sudo ln -s /etc/nginx/sites-available/graduationplan /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t          # doit afficher "syntax is ok" / "test is successful"
sudo systemctl restart nginx
```

---

## 7. Pare-feu (si ufw actif)

```bash
sudo ufw allow 80/tcp
sudo ufw allow OpenSSH
sudo ufw enable
```

---

## 8. Vérification

Depuis le navigateur d'une machine du même réseau : `http://192.168.1.50/`

- La page d'accueil Angular doit s'afficher.
- Connexion avec `k.penuel` / `Penuel01` → doit atterrir sur `/admin`.
- `http://192.168.1.50/admin/` (Django admin) doit aussi être accessible avec
  ce même compte.

En cas de souci :

```bash
sudo journalctl -u graduationplan-backend -f    # logs gunicorn/Django
sudo tail -f /var/log/nginx/error.log           # logs nginx
```

---

## Mettre à jour après un nouveau `git push`

```bash
cd /opt/graduation-plan/backend
git pull
source venv/bin/activate
pip install -r requirements.txt
export DJANGO_SETTINGS_MODULE=Graduation_Plan_backend.settings_production
set -a; source .env; set +a
python manage.py migrate
python manage.py collectstatic --noinput
sudo systemctl restart graduationplan-backend

cd /opt/graduation-plan/frontend-src
git pull
npm install
npx ng build --configuration production
sudo rm -rf /opt/graduation-plan/frontend/browser
sudo cp -r dist/Graduation_Plan_frontend/browser /opt/graduation-plan/frontend/
```
