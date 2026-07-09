# 🌿 SasyaAmrit — Farm E-Commerce Website

Full-stack Flask e-commerce website for SasyaAmrit Wellness Farm, Yamuna Nagar.

## Features
- 🛒 Product catalog with categories & search
- 🧺 Shopping cart with quantity management
- 📦 Checkout with COD / UPI / Bank Transfer
- ✅ Order confirmation with order tracking
- 🔐 Admin dashboard (orders, products, revenue)
- 📱 WhatsApp integration for customer messaging
- 📊 Sales analytics dashboard

## Admin Credentials (Change These!)
- URL: `/admin/login`
- Username: `admin`
- Password: `sasyaamrit2025`

---

## 🚀 LOCAL SETUP (Run on Your Computer)

### Step 1: Install Python
Download Python 3.11+ from https://python.org/downloads

### Step 2: Setup the project
```bash
cd sasyaamrit
python -m venv venv

# On Windows:
venv\Scripts\activate

# On Mac/Linux:
source venv/bin/activate

pip install -r requirements.txt
```

### Step 3: Run the website
```bash
python app.py
```

Open browser: http://localhost:5000
Admin panel: http://localhost:5000/admin/login

---

## 🌐 HOSTING — MOST ECONOMICAL OPTIONS

### Option 1: Railway.app — RECOMMENDED (₹0 Free / ~₹500/mo paid)
**Best for: Beginners, always-on website**

1. Create account at https://railway.app
2. Install Railway CLI: `npm install -g @railway/cli`
3. In your project folder:
   ```bash
   railway login
   railway init
   railway up
   ```
4. Your site goes live at `yourapp.railway.app`
5. Custom domain (sasyaamrit.in) → Add in Railway settings → DNS

**Free tier:** 500 hours/month (enough for small traffic)
**Paid:** $5/month (~₹420) for always-on

---

### Option 2: Render.com — ALSO FREE
**Best for: Completely free hosting**

1. Push code to GitHub:
   ```bash
   git init
   git add .
   git commit -m "Initial commit"
   # Create repo on github.com, then:
   git remote add origin https://github.com/YOUR_USERNAME/sasyaamrit.git
   git push -u origin main
   ```
2. Go to https://render.com → New → Web Service
3. Connect your GitHub repo
4. Set:
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`
5. Click Deploy

**Free tier:** Sleeps after 15min inactivity (wakes in ~30s)
**Paid:** $7/month (~₹580) for always-on

---

### Option 3: VPS — CHEAPEST ALWAYS-ON (₹200-400/mo)
**Best for: Best value, full control**

Providers: DigitalOcean, Hetzner, Hostinger VPS

```bash
# On your VPS (Ubuntu 22.04):
sudo apt update && sudo apt install python3-pip nginx -y
pip3 install gunicorn flask flask-sqlalchemy

# Upload your files, then:
gunicorn --bind 0.0.0.0:8000 app:app &

# Configure Nginx as reverse proxy (ask for help if needed)
```

**Cost:** Hetzner CX11 = €3.79/month (~₹340) — best value

---

### Option 4: PythonAnywhere — EASIEST (Free / ₹400/mo)
**Best for: Absolute beginners**

1. Create account at https://www.pythonanywhere.com
2. Go to Dashboard → Web → Add new web app
3. Choose Flask, Python 3.11
4. Upload files via Files tab
5. In Bash console:
   ```bash
   pip install flask flask-sqlalchemy --user
   ```
6. Set WSGI file to point to your app.py
7. Click Reload

**Free tier:** 1 web app, yourname.pythonanywhere.com
**Paid:** $5/month (~₹420) for custom domain

---

## 🌐 CUSTOM DOMAIN SETUP

1. Buy domain from: GoDaddy / BigRock / Namecheap (~₹700-1200/year)
   - Suggested: `sasyaamrit.in` (~₹700/year)

2. Point domain to your hosting:
   - Railway/Render: Add CNAME record → `yourapp.railway.app`
   - VPS: Add A record → your server IP

---

## 🔐 BEFORE GOING LIVE — IMPORTANT

Change in `app.py` line 9:
```python
app.secret_key = 'YOUR-SUPER-SECRET-KEY-HERE-CHANGE-THIS'
```

Change admin password in database:
```python
from werkzeug.security import generate_password_hash
# Update password hash in DB via Flask shell
```

---

## 📱 RECOMMENDED HOSTING PATH FOR YOU

1. **Today:** Run locally on your computer to test
2. **Week 1:** Deploy FREE on Railway or Render
3. **Month 2:** Buy `sasyaamrit.in` domain (~₹700/yr)
4. **Month 3:** Upgrade to paid plan if orders pick up

**Total first-year cost:** ₹700 (domain only, hosting free)
