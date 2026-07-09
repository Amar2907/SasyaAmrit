from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os
import json

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'sasyaamrit-secret-key-change-in-production')
# Use a persistent external database (e.g. free Postgres on Neon/Supabase) if configured
# via the DATABASE_URL environment variable — this survives Render restarts/redeploys.
# Falls back to a local SQLite file for local development only (NOT persistent on Render free tier).
database_url = os.environ.get('DATABASE_URL', '').strip().strip('"').strip("'")
if database_url:
    # SQLAlchemy 1.4+ requires 'postgresql://' — Render/Heroku-style URLs sometimes use 'postgres://'
    if database_url.startswith('postgres://'):
        database_url = database_url.replace('postgres://', 'postgresql://', 1)
    # Safety net: Neon (and most managed Postgres) require SSL. If the pasted connection
    # string is missing sslmode, add it rather than fail with a confusing connection error.
    if 'sslmode' not in database_url:
        separator = '&' if '?' in database_url else '?'
        database_url = f'{database_url}{separator}sslmode=require'
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url
    # Neon's free tier auto-suspends its compute after a few minutes of inactivity to save cost.
    # Without these options, a connection sitting in the pool across a suspend goes stale, and
    # the next request fails with "SSL connection has been closed unexpectedly". pool_pre_ping
    # tests each connection before use and transparently reconnects if it's gone stale;
    # pool_recycle forces connections to refresh well before Neon's own idle-suspend timing.
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'pool_pre_ping': True,
        'pool_recycle': 180,
    }
else:
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'instance', 'sasyaamrit.db')
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_path}'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Razorpay configuration (for card / netbanking / wallet payments)
# Sign up free at razorpay.com, get these from Dashboard > Settings > API Keys
RAZORPAY_KEY_ID = os.environ.get('RAZORPAY_KEY_ID', '')
RAZORPAY_KEY_SECRET = os.environ.get('RAZORPAY_KEY_SECRET', '')
RAZORPAY_ENABLED = bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)

db = SQLAlchemy(app)

@app.after_request
def add_no_cache_headers(response):
    # Prevent mobile browsers (esp. iOS Safari) from serving stale cached pages
    if response.content_type and 'text/html' in response.content_type:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response

# ─── Models ───────────────────────────────────────────────────────────────────

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(50), nullable=False)  # e.g. "1 Litre", "500g"
    category = db.Column(db.String(80), nullable=False)
    stock = db.Column(db.Integer, default=100)
    image_emoji = db.Column(db.String(10), default='🌿')
    badge = db.Column(db.String(40), default='')  # e.g. "Bestseller"
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    order_items = db.relationship('OrderItem', backref='product', lazy=True)

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_name = db.Column(db.String(120), nullable=False)
    customer_email = db.Column(db.String(120), nullable=False)
    customer_phone = db.Column(db.String(20), nullable=False)
    address = db.Column(db.Text, nullable=False)
    pincode = db.Column(db.String(10), nullable=False)
    total_amount = db.Column(db.Float, nullable=False)
    payment_method = db.Column(db.String(40), default='COD')
    payment_status = db.Column(db.String(30), default='Pending')  # Pending, Paid, Failed
    razorpay_order_id = db.Column(db.String(80), default='')
    razorpay_payment_id = db.Column(db.String(80), default='')
    status = db.Column(db.String(40), default='Pending')
    notes = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    items = db.relationship('OrderItem', backref='order', lazy=True)

class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    price_at_order = db.Column(db.Float, nullable=False)

class AdminUser(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)

class SiteSetting(db.Model):
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.Text, default='')

class SiteAsset(db.Model):
    """Stores uploaded binary assets (like the logo) in the database itself,
    so they persist even on hosts with ephemeral/temporary filesystems (e.g. Render free tier)."""
    key = db.Column(db.String(80), primary_key=True)
    data = db.Column(db.LargeBinary, nullable=False)
    mimetype = db.Column(db.String(50), default='image/png')
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class ContactMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    contact_info = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    read = db.Column(db.Boolean, default=False)

# ─── Settings Helpers ─────────────────────────────────────────────────────────

DEFAULT_SETTINGS = {
    'contact_email': 'cafevillage@icloud.com',
    'contact_phone': '+91 98779 46117',
    'contact_address': 'Yamuna Nagar, Haryana 135001',
    'contact_hours': 'Mon–Sat: 7am–7pm',
    'whatsapp_number': '919877946117',
    'upi_id': '9877946117@upi',
    'upi_payee_name': 'SasyaAmrit',

    # Homepage — Hero
    'home_hero_title_line1': 'Where the Soil is Alive',
    'home_hero_title_line2': 'and Every Harvest Tells a Story',
    'home_hero_description': "From the shade of our ancient Amla trees to the honey our bees make from lemon blossom — every product at SasyaAmrit carries the memory of the soil it came from, the hands that tended it, and the season it belongs to.",
    'home_hero_badges': '🌳 Agroforestry Farm, 🐄 A2 Desi Cows, 🍋 Fresh Seasonal Harvest, 🌿 Zero Chemicals',
    'home_trust_bar': '✅ FSSAI Registered, 🌿 Zero Synthetic Chemicals, 🐄 Gir & Sahiwal A2 Cows, 🍋 Lemon & Amla Trees On-Farm, 📦 Farm-to-Door Delivery',

    # Homepage — Story snippet
    'home_story_heading': "Rooted in Haryana, Growing for Your Family's Health",
    'home_story_para1': "SasyaAmrit began not with a business plan, but with a question: what would truly honest food look like? No compromises, no shortcuts — just the patience to farm the way our grandparents did, layered with everything modern agroecological science has taught us.",
    'home_story_para2': "Our mature Amla trees form the living canopy of the farm, their gnarled branches providing dappled shade for the turmeric and herb beds below. Moringa stands sentinel at the corners, fixing nitrogen silently into the soil. Lemon trees line the inner pathways, their blossoms feeding our bees and filling the air with fragrance every spring.",
    'home_story_para3': "Beneath it all, our Gir and Sahiwal cows graze and give back — their milk becomes ghee, their manure becomes the compost that feeds everything else. It is a closed loop, a living system, and it produces food with a depth of flavour and nourishment that no factory can replicate.",

    # Homepage — Section headings
    'home_products_heading': 'From the Farm This Season',
    'home_products_subheading': 'Freshest picks — harvested, processed and packed on-farm',
    'home_boxes_heading': 'Seasonal Harvest Boxes',
    'home_boxes_subheading': "Curated directly from what's freshest on the farm — limited quantities every week",
    'home_why_heading': 'Why Families Choose SasyaAmrit',
    'home_why_subheading': 'Not marketing promises — real farming principles you can see, smell and taste',

    # About page
    'about_hero_title': 'The Story of SasyaAmrit',
    'about_hero_subtitle': 'A farm built not on ambition alone, but on the quiet conviction that the earth, if listened to carefully, already knows how to heal — itself and us.',
    'about_story_body': '''## How It All Began
The land in Yamuna Nagar had been sitting quietly for years — neither particularly fertile nor barren, just waiting. When our family first walked it, most people saw a patch of ground. We saw something else: the ghost of an old mango grove in the soil's deep colour, a seasonal stream's memory in the way the earth dipped at the western edge, and the skeletal remains of what had once been a thriving, layered ecosystem before decades of monoculture had simplified it into near-silence.
We decided not to fight the land but to read it. Before a single seed was sown, we spent months simply observing — where the morning light fell longest, where the wind came through strongest, which corners stayed moist longest after rain. That patience, we discovered, is the real first act of farming.

> We are not growing products. We are rebuilding an ecosystem that happens to produce extraordinary food as a natural consequence of its health.

## Building the Canopy — Layer by Layer
The farm's design follows a principle borrowed from natural forests: vertical stratification. A healthy forest does not grow in a single flat plane. It grows in layers — canopy, mid-story, understorey, ground cover and root zone — each layer supporting the others, each one home to different organisms and performing different ecological functions.

### The Amla Canopy — Our Elders
The uppermost canopy of our farm belongs to the Amla — Indian Gooseberry. These are not young trees. We planted mature grafted specimens specifically because we wanted the farm to feel and function like an established ecosystem from the earliest possible moment. Today, their broad, feathery branches provide dappled shade for everything below, their root systems break hardpan, and from November through February their fruit hangs in heavy green clusters — one of nature's most potent concentrations of Vitamin C.
The Amla harvest is a ritual on our farm. Every morning during the season, we hand-pick only fully mature fruit, leaving underripe ones to develop fully. Nothing is mechanically shaken or rushed. The result is amla with a flavour complexity — tart, astringent, then sweetly lingering — that commercially harvested amla simply cannot match.

### Moringa at the Corners — The Quiet Givers
At each corner of the farm and along the northern edge, Moringa trees stand like sentinels. Fast-growing and deep-rooted, they serve multiple roles simultaneously: their roots fix atmospheric nitrogen back into the soil, reducing our dependence on any external input; their leaf biomass, when dropped and incorporated, adds organic matter faster than almost any other species; and their leaves, harvested carefully every 45–60 days, become our shade-dried moringa powder — packed with iron, all eight essential amino acids, calcium and antioxidants that genuinely rival any imported superfood supplement.

### The Lemon Groves — Where the Bees Begin
Perhaps the most sensory part of the farm is the lemon grove — rows of mature lemon trees whose blossoms, in February and March, fill the entire property with a fragrance that stops you mid-step. These trees are never sprayed. Not even organic-certified sprays — we prefer to let the ecosystem manage itself, and so far it has done so with remarkable stability.
The lemon blossom is also the starting point of our honey's annual flavour story. Our beehives, positioned along the southern edge of the grove, produce a spring honey that carries unmistakable citrus notes — floral, bright, and lighter in colour than the deeper, more complex autumn honey made from amla blossom and tulsi. Every jar is different. That is the point.

### The Herb Beds & Root Crops — The Understorey
Beneath the Amla canopy, in the dappled light that filters through those feathery branches, we grow our medicinal herb strips: Tulsi in dedicated mono-beds to prevent cross-contamination during harvest, Lemongrass along the borders where its aromatic oils create a natural insect barrier, and Ashwagandha in the cooler sections where it winters quietly before being excavated root-intact in March and April.
Turmeric grows in raised mulched beds — 30cm high, heavily covered in paddy straw to maintain moisture and suppress weeds. These beds are never dug by machine. Every rhizome is unearthed by hand, washed in clean water, cured in shade for three weeks to allow the curcumin content to concentrate, and then stone-milled in small batches.

## Our Animals — The Heartbeat of the System
A farm without animals is, in our view, an incomplete farm. Our Gir and Sahiwal cows — both indigenous breeds prized for their A2 beta-casein milk — are the metabolic engine of everything here. Their milk, rich and golden from grazing on seasonal grasses, becomes our bilona ghee: churned from curd using the traditional wooden churner, not from cream, preserving the full spectrum of fat-soluble vitamins and butyric acid that makes real ghee so nourishing.
Their manure — composted carefully for 90 days in covered pits with vermicompost inoculants — becomes the only fertiliser this farm needs. We have not purchased a single bag of external fertiliser since the first year. The farm feeds itself.
Free-range desi chickens rotate behind the cows, scratching through the manure pats, eating parasitic larvae and aerating the soil with every step. They are not pets, but they are partners — quiet, efficient, and essential.

## The Seasonal Boxes — Our Favourite Idea
The most honest thing we do at SasyaAmrit is our seasonal harvest boxes. Rather than pretending that every product is available year-round — as most food brands do — we embrace seasonality completely. The Winter Wellness Box is built around what peaks in the cool months: amla, turmeric, the deep amber honey of autumn. The Summer Box reflects what the farm offers under the heat: lemons, cooling lemongrass, the lighter spring honey, and the clarified ghee that stores well through summer.
We limit boxes to what we can genuinely pack fresh each week. When they're gone, they're gone. We think that's exactly as it should be.''',
}

CONTACT_SETTING_KEYS = ['contact_email', 'contact_phone', 'contact_address', 'contact_hours',
                        'whatsapp_number', 'upi_id', 'upi_payee_name']

HOMEPAGE_SETTING_KEYS = ['home_hero_title_line1', 'home_hero_title_line2', 'home_hero_description',
                        'home_hero_badges', 'home_trust_bar', 'home_story_heading',
                        'home_story_para1', 'home_story_para2', 'home_story_para3',
                        'home_products_heading', 'home_products_subheading',
                        'home_boxes_heading', 'home_boxes_subheading',
                        'home_why_heading', 'home_why_subheading']

ABOUT_SETTING_KEYS = ['about_hero_title', 'about_hero_subtitle', 'about_story_body']

def get_setting(key):
    row = SiteSetting.query.get(key)
    if row and row.value:
        return row.value
    return DEFAULT_SETTINGS.get(key, '')

def get_all_settings():
    return {k: get_setting(k) for k in DEFAULT_SETTINGS}

def seed_settings():
    for key, value in DEFAULT_SETTINGS.items():
        if not SiteSetting.query.get(key):
            db.session.add(SiteSetting(key=key, value=value))
    db.session.commit()

@app.context_processor
def inject_settings():
    return {'site_settings': get_all_settings(), 'razorpay_enabled': RAZORPAY_ENABLED, 'razorpay_key_id': RAZORPAY_KEY_ID}

def parse_story_markup(text):
    """Turns simple '## Heading', '### Subheading', '> quote' plain-text markup
    into structured blocks the template can style. Everything else is a paragraph."""
    blocks = []
    for raw_line in text.split('\n'):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith('### '):
            blocks.append({'type': 'h3', 'text': line[4:].strip()})
        elif line.startswith('## '):
            blocks.append({'type': 'h2', 'text': line[3:].strip()})
        elif line.startswith('> '):
            blocks.append({'type': 'quote', 'text': line[2:].strip()})
        else:
            blocks.append({'type': 'p', 'text': line})
    return blocks

def parse_csv_setting(text):
    return [x.strip() for x in text.split(',') if x.strip()]

# ─── Seed Data ────────────────────────────────────────────────────────────────

def seed_products():
    if Product.query.count() == 0:
        products = [
            # ── Dairy ──
            Product(name="A2 Desi Ghee", description="Pure bilona-method ghee from our Gir & Sahiwal cows. Slow-churned from curd, not cream — the traditional way that preserves butyric acid, vitamins A, D, E & K. Golden, aromatic, and utterly nourishing.", price=850, unit="1 Litre", category="Dairy", image_emoji="🧈", badge="Bestseller", stock=50),
            Product(name="Fresh A2 Raw Milk", description="Morning-fresh milk from our grass-fed indigenous cows. No hormones, no antibiotics, no homogenisation. Delivered within hours of milking — the way milk was always meant to be.", price=80, unit="1 Litre", category="Dairy", image_emoji="🥛", badge="Fresh Daily", stock=30),

            # ── Superfoods ──
            Product(name="Moringa Leaf Powder", description="Hand-harvested moringa leaves shade-dried at low temperature to preserve all 92 nutrients. Our moringa grows on the farm corners where it fixes nitrogen into the soil while giving you nature's most complete superfood.", price=380, unit="250g", category="Superfoods", image_emoji="🌿", badge="High Demand", stock=80),
            Product(name="Ashwagandha Root Powder", description="Roots carefully excavated at 7–8 months when withanolide content peaks. Stone-milled cold to protect the active compounds. Pure, unadulterated adaptogen — nothing added, nothing removed.", price=520, unit="200g", category="Superfoods", image_emoji="🌱", badge="Adaptogen", stock=60),
            Product(name="Amla Powder", description="Indian gooseberry from our mature Amla trees — the canopy guardians of our farm. Hand-picked in the November–January window at peak Vitamin C content, shade-dried and cold-milled. Nature's finest immunity booster.", price=280, unit="200g", category="Superfoods", image_emoji="🟢", badge="", stock=70),

            # ── Spices ──
            Product(name="Turmeric Powder", description="Curcuma longa rhizomes grown in raised mulched beds under our Amla canopy. Harvested at 8 months, cured for 3 weeks, then stone-ground on-farm. Deep orange, high curcumin — tested and verified.", price=220, unit="250g", category="Spices", image_emoji="🟡", badge="", stock=100),
            Product(name="Turmeric Latte Mix", description="Our farm turmeric blended with black pepper, dry ginger, cardamom and cinnamon in precise Ayurvedic ratios. The black pepper activates curcumin absorption by 2000%. Just whisk into warm A2 milk.", price=320, unit="200g", category="Beverages", image_emoji="☕", badge="Popular", stock=85),

            # ── Honey ──
            Product(name="Raw Wildflower Honey", description="Cold-extracted, unheated, unfiltered honey from our beehives foraging freely on amla blossom, lemon flowers, tulsi, lemongrass and moringa. Every jar is a seasonal flavour snapshot of our living farm.", price=650, unit="500g", category="Honey", image_emoji="🍯", badge="Raw & Pure", stock=40),
            Product(name="Tulsi-Infused Honey", description="Raw honey slow-infused with fresh holy basil harvested at dawn before the essential oils volatilise. Deeply aromatic, antimicrobial, and a powerful daily immunity ritual.", price=750, unit="500g", category="Honey", image_emoji="🫙", badge="Limited", stock=25),

            # ── Herbal Teas ──
            Product(name="Tulsi Herbal Tea", description="Ocimum sanctum leaves harvested just before flowering — when essential oil content is at its absolute peak. Shade-dried slowly, never heat-treated. Clean, clarifying, and deeply calming.", price=180, unit="100g", category="Herbal Teas", image_emoji="🍵", badge="", stock=90),
            Product(name="Lemongrass Tea", description="Cut at exactly 10cm height to protect the growing crown and ensure regrowth. Our lemongrass is never sprayed — the aromatic oils you smell are 100% natural. Aids digestion, reduces bloating, calms the mind.", price=150, unit="100g", category="Herbal Teas", image_emoji="🍃", badge="", stock=90),

            # ── Fresh Fruits ──
            Product(name="Fresh Amla (Indian Gooseberry)", description="Crisp, tangy amla straight from our mature trees. Packed with Vitamin C — one amla equals 20 oranges. Best eaten raw with a pinch of salt or blended into a morning shot. Seasonal: November to February.", price=120, unit="500g", category="Fresh Fruits", image_emoji="🫐", badge="Seasonal", stock=60),
            Product(name="Farm Lemons", description="Sun-ripened lemons from our lemon trees — grown without any chemical sprays. Thick-skinned, intensely fragrant, high-juice variety. Perfect for daily detox water, pickling, and cooking.", price=60, unit="500g", category="Fresh Fruits", image_emoji="🍋", badge="", stock=80),

            # ── Seasonal Boxes ──
            Product(name="Winter Wellness Box", description="A curated seasonal harvest box: Fresh Amla (500g) · Turmeric Powder (250g) · Raw Honey (250g) · Tulsi Tea (50g) · Moringa Powder (100g). Handpacked from what's freshest on the farm that week. Limited to 20 boxes per week.", price=1299, unit="1 Box", category="Seasonal Boxes", image_emoji="📦", badge="Limited", stock=20),
            Product(name="Summer Fruit & Herb Box", description="Peak-summer harvest box: Farm Lemons (1kg) · Lemongrass Tea (100g) · Tulsi-Infused Honey (250g) · Ashwagandha Powder (100g) · A2 Ghee (500ml). Everything your family needs through the hot months — cooling, nourishing, immunity-building.", price=1499, unit="1 Box", category="Seasonal Boxes", image_emoji="🌞", badge="Bestseller", stock=15),
            Product(name="Family Staples Box", description="Monthly essentials from our farm: A2 Ghee (1L) · Raw Milk tokens (7 days) · Turmeric Powder (250g) · Raw Honey (500g) · Seasonal Fruit (1kg). A recurring farm-to-family relationship — fresh, honest, and consistent.", price=1899, unit="1 Box", category="Seasonal Boxes", image_emoji="🏡", badge="Monthly", stock=30),

            # ── Garden ──
            Product(name="Cow Dung Compost", description="Well-rotted, microbially active compost from our Gir cows. Screened, aged, and ready to use. Transforms any kitchen garden or pot plant. Zero synthetic inputs — pure closed-loop farm fertility.", price=120, unit="5 kg", category="Garden", image_emoji="🪴", badge="", stock=200),
        ]
        for p in products:
            db.session.add(p)
        db.session.commit()

def seed_admin():
    if AdminUser.query.count() == 0:
        admin = AdminUser(username='admin', password_hash=generate_password_hash('sasyaamrit2025'))
        db.session.add(admin)
        db.session.commit()

# ─── Cart Helpers ─────────────────────────────────────────────────────────────

def get_cart():
    return session.get('cart', {})

def get_cart_count():
    return sum(get_cart().values())

def get_cart_total():
    cart = get_cart()
    total = 0
    for pid, qty in cart.items():
        p = Product.query.get(int(pid))
        if p:
            total += p.price * qty
    return total

# ─── Public Routes ────────────────────────────────────────────────────────────

@app.route('/healthz')
def healthz():
    # Deliberately lightweight — no DB queries — so keep-alive pings stay fast and cheap.
    return 'OK', 200

@app.route('/')
def index():
    featured = Product.query.filter_by(active=True).limit(6).all()
    categories = db.session.query(Product.category).distinct().all()
    categories = [c[0] for c in categories]
    hero_badges = parse_csv_setting(get_setting('home_hero_badges'))
    trust_bar = parse_csv_setting(get_setting('home_trust_bar'))
    return render_template('index.html', featured=featured, categories=categories,
                           cart_count=get_cart_count(), hero_badges=hero_badges, trust_bar=trust_bar)

@app.route('/shop')
def shop():
    category = request.args.get('category', '')
    search = request.args.get('q', '')
    query = Product.query.filter_by(active=True)
    if category:
        query = query.filter_by(category=category)
    if search:
        query = query.filter(Product.name.ilike(f'%{search}%'))
    products = query.all()
    categories = db.session.query(Product.category).distinct().all()
    categories = [c[0] for c in categories]
    return render_template('shop.html', products=products, categories=categories,
                           selected_category=category, search=search,
                           cart_count=get_cart_count())

@app.route('/product/<int:pid>')
def product_detail(pid):
    product = Product.query.get_or_404(pid)
    related = Product.query.filter_by(category=product.category, active=True).filter(Product.id != pid).limit(3).all()
    return render_template('product.html', product=product, related=related,
                           cart_count=get_cart_count())

@app.route('/about')
def about():
    story_blocks = parse_story_markup(get_setting('about_story_body'))
    return render_template('about.html', cart_count=get_cart_count(), story_blocks=story_blocks)

@app.route('/contact', methods=['GET', 'POST'])
def contact():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        contact_info = request.form.get('contact_info', '').strip()
        message = request.form.get('message', '').strip()
        if name and contact_info and message:
            msg = ContactMessage(name=name, contact_info=contact_info, message=message)
            db.session.add(msg)
            db.session.commit()
            flash('Thank you! Your message has been sent. We will get back to you shortly.', 'success')
        else:
            flash('Please fill in all fields before sending.', 'error')
        return redirect(url_for('contact'))
    return render_template('contact.html', cart_count=get_cart_count())

# ─── Cart Routes ──────────────────────────────────────────────────────────────

@app.route('/cart')
def cart():
    cart = get_cart()
    items = []
    for pid, qty in cart.items():
        p = Product.query.get(int(pid))
        if p:
            items.append({'product': p, 'qty': qty, 'subtotal': p.price * qty})
    return render_template('cart.html', items=items, total=get_cart_total(),
                           cart_count=get_cart_count())

@app.route('/cart/add/<int:pid>', methods=['POST'])
def add_to_cart(pid):
    product = Product.query.get(pid)
    if not product:
        flash('That product is no longer available.', 'error')
        return redirect(request.referrer or url_for('shop'))
    try:
        qty = int(request.form.get('qty', 1))
    except (ValueError, TypeError):
        qty = 1
    qty = max(1, min(qty, 99))  # clamp to a sane, safe range
    cart = get_cart()
    cart[str(pid)] = cart.get(str(pid), 0) + qty
    session['cart'] = cart
    flash('Added to cart!', 'success')
    return redirect(request.referrer or url_for('shop'))

@app.route('/cart/update', methods=['POST'])
def update_cart():
    pid = request.form.get('pid')
    try:
        qty = int(request.form.get('qty', 1))
    except (ValueError, TypeError):
        qty = 1
    cart = get_cart()
    if qty <= 0:
        cart.pop(str(pid), None)
    else:
        cart[str(pid)] = min(qty, 99)
    session['cart'] = cart
    return redirect(url_for('cart'))

@app.route('/cart/remove/<pid>')
def remove_from_cart(pid):
    cart = get_cart()
    cart.pop(str(pid), None)
    session['cart'] = cart
    return redirect(url_for('cart'))

# ─── Checkout ─────────────────────────────────────────────────────────────────

import hmac
import hashlib
import urllib.parse

try:
    import requests
except ImportError:
    requests = None

def create_razorpay_order(amount_rupees, receipt):
    """Creates an order on Razorpay's servers. Amount must be in paise (INR x 100)."""
    if not RAZORPAY_ENABLED or requests is None:
        return None
    try:
        resp = requests.post(
            'https://api.razorpay.com/v1/orders',
            auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET),
            json={
                'amount': int(round(amount_rupees * 100)),
                'currency': 'INR',
                'receipt': receipt,
                'payment_capture': 1
            },
            timeout=10
        )
        if resp.status_code == 200:
            return resp.json()
        return None
    except Exception:
        return None

def build_upi_link(amount, order_id):
    upi_id = get_setting('upi_id')
    payee_name = get_setting('upi_payee_name')
    params = {
        'pa': upi_id,
        'pn': payee_name,
        'am': f'{amount:.2f}',
        'cu': 'INR',
        'tn': f'SasyaAmrit Order {order_id}'
    }
    return 'upi://pay?' + urllib.parse.urlencode(params)

@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    cart = get_cart()
    if not cart:
        return redirect(url_for('shop'))
    if request.method == 'POST':
        payment_method = request.form.get('payment', 'COD')
        order = Order(
            customer_name=request.form['name'],
            customer_email=request.form['email'],
            customer_phone=request.form['phone'],
            address=request.form['address'],
            pincode=request.form['pincode'],
            total_amount=get_cart_total(),
            payment_method=payment_method,
            payment_status='Pending',
            notes=request.form.get('notes', '')
        )
        db.session.add(order)
        db.session.flush()
        for pid, qty in cart.items():
            p = Product.query.get(int(pid))
            if p:
                item = OrderItem(order_id=order.id, product_id=p.id,
                                 quantity=qty, price_at_order=p.price)
                db.session.add(item)

        if payment_method == 'Card':
            rp_order = create_razorpay_order(order.total_amount, f'order-{order.id}')
            if rp_order:
                order.razorpay_order_id = rp_order['id']
                db.session.commit()
                session['cart'] = {}
                return redirect(url_for('razorpay_pay', oid=order.id))
            else:
                # Razorpay not configured — fall back gracefully
                db.session.commit()
                session['cart'] = {}
                flash('Card payments are temporarily unavailable. Your order was placed — please pay via UPI or Cash on Delivery. We will contact you to confirm.', 'error')
                return redirect(url_for('order_confirm', oid=order.id))

        db.session.commit()
        session['cart'] = {}
        flash(f'Order #{order.id} placed successfully! We will contact you shortly.', 'success')
        return redirect(url_for('order_confirm', oid=order.id))
    items = []
    for pid, qty in cart.items():
        p = Product.query.get(int(pid))
        if p:
            items.append({'product': p, 'qty': qty, 'subtotal': p.price * qty})
    return render_template('checkout.html', items=items, total=get_cart_total(),
                           cart_count=get_cart_count())

@app.route('/checkout/razorpay/pay/<int:oid>')
def razorpay_pay(oid):
    order = Order.query.get_or_404(oid)
    if not order.razorpay_order_id:
        flash('Payment session expired. Please try again.', 'error')
        return redirect(url_for('shop'))
    return render_template('razorpay_pay.html', order=order, cart_count=0)

@app.route('/checkout/razorpay/verify', methods=['POST'])
def razorpay_verify():
    data = request.get_json(force=True)
    order_id = data.get('razorpay_order_id', '')
    payment_id = data.get('razorpay_payment_id', '')
    signature = data.get('razorpay_signature', '')

    order = Order.query.filter_by(razorpay_order_id=order_id).first()
    if not order:
        return jsonify({'success': False, 'message': 'Order not found'}), 404

    # Verify signature to confirm payment is genuine
    body = f'{order_id}|{payment_id}'
    expected_signature = hmac.new(
        RAZORPAY_KEY_SECRET.encode(), body.encode(), hashlib.sha256
    ).hexdigest()

    if hmac.compare_digest(expected_signature, signature):
        order.payment_status = 'Paid'
        order.razorpay_payment_id = payment_id
        order.status = 'Confirmed'
        db.session.commit()
        return jsonify({'success': True, 'redirect': url_for('order_confirm', oid=order.id)})
    else:
        order.payment_status = 'Failed'
        db.session.commit()
        return jsonify({'success': False, 'message': 'Signature verification failed'}), 400

@app.route('/order/confirm/<int:oid>')
def order_confirm(oid):
    order = Order.query.get_or_404(oid)
    upi_link = build_upi_link(order.total_amount, order.id) if order.payment_method == 'UPI' else None
    return render_template('order_confirm.html', order=order, cart_count=0, upi_link=upi_link)

# ─── Admin Routes ─────────────────────────────────────────────────────────────

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        user = AdminUser.query.filter_by(username=request.form['username']).first()
        if user and check_password_hash(user.password_hash, request.form['password']):
            session['admin_logged_in'] = True
            return redirect(url_for('admin_dashboard'))
        flash('Invalid credentials', 'error')
    return render_template('admin/login.html')

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('index'))

@app.route('/admin')
@admin_required
def admin_dashboard():
    total_orders = Order.query.count()
    pending = Order.query.filter_by(status='Pending').count()
    revenue = db.session.query(db.func.sum(Order.total_amount)).scalar() or 0
    recent_orders = Order.query.order_by(Order.created_at.desc()).limit(10).all()
    return render_template('admin/dashboard.html', total_orders=total_orders,
                           pending=pending, revenue=revenue, recent_orders=recent_orders)

@app.route('/admin/products')
@admin_required
def admin_products():
    products = Product.query.all()
    return render_template('admin/products.html', products=products)

@app.route('/admin/products/add', methods=['GET', 'POST'])
@admin_required
def admin_add_product():
    if request.method == 'POST':
        p = Product(
            name=request.form['name'],
            description=request.form['description'],
            price=float(request.form['price']),
            unit=request.form['unit'],
            category=request.form['category'],
            stock=int(request.form['stock']),
            image_emoji=request.form.get('image_emoji', '🌿'),
            badge=request.form.get('badge', ''),
            active='active' in request.form
        )
        db.session.add(p)
        db.session.commit()
        flash('Product added!', 'success')
        return redirect(url_for('admin_products'))
    return render_template('admin/product_form.html', product=None)

@app.route('/admin/products/edit/<int:pid>', methods=['GET', 'POST'])
@admin_required
def admin_edit_product(pid):
    p = Product.query.get_or_404(pid)
    if request.method == 'POST':
        p.name = request.form['name']
        p.description = request.form['description']
        p.price = float(request.form['price'])
        p.unit = request.form['unit']
        p.category = request.form['category']
        p.stock = int(request.form['stock'])
        p.image_emoji = request.form.get('image_emoji', '🌿')
        p.badge = request.form.get('badge', '')
        p.active = 'active' in request.form
        db.session.commit()
        flash('Product updated!', 'success')
        return redirect(url_for('admin_products'))
    return render_template('admin/product_form.html', product=p)

@app.route('/admin/products/delete/<int:pid>')
@admin_required
def admin_delete_product(pid):
    p = Product.query.get_or_404(pid)
    p.active = False
    db.session.commit()
    flash('Product removed from store.', 'success')
    return redirect(url_for('admin_products'))

@app.route('/admin/orders')
@admin_required
def admin_orders():
    orders = Order.query.order_by(Order.created_at.desc()).all()
    return render_template('admin/orders.html', orders=orders)

@app.route('/admin/orders/<int:oid>')
@admin_required
def admin_order_detail(oid):
    order = Order.query.get_or_404(oid)
    return render_template('admin/order_detail.html', order=order)

@app.route('/admin/orders/update/<int:oid>', methods=['POST'])
@admin_required
def admin_update_order(oid):
    order = Order.query.get_or_404(oid)
    order.status = request.form['status']
    db.session.commit()
    flash('Order status updated!', 'success')
    return redirect(url_for('admin_order_detail', oid=oid))

@app.route('/admin/orders/mark-paid/<int:oid>')
@admin_required
def admin_mark_paid(oid):
    order = Order.query.get_or_404(oid)
    order.payment_status = 'Paid'
    db.session.commit()
    flash(f'Order #{order.id} marked as paid.', 'success')
    return redirect(url_for('admin_order_detail', oid=oid))

@app.route('/admin/settings', methods=['GET', 'POST'])
@admin_required
def admin_settings():
    if request.method == 'POST':
        for key in CONTACT_SETTING_KEYS:
            value = request.form.get(key, '').strip()
            row = SiteSetting.query.get(key)
            if row:
                row.value = value
            else:
                db.session.add(SiteSetting(key=key, value=value))
        db.session.commit()
        flash('Contact details updated!', 'success')
        return redirect(url_for('admin_settings'))
    return render_template('admin/settings.html', settings=get_all_settings())

@app.route('/admin/content', methods=['GET', 'POST'])
@admin_required
def admin_content():
    if request.method == 'POST':
        for key in HOMEPAGE_SETTING_KEYS + ABOUT_SETTING_KEYS:
            value = request.form.get(key, '').strip()
            row = SiteSetting.query.get(key)
            if row:
                row.value = value
            else:
                db.session.add(SiteSetting(key=key, value=value))
        db.session.commit()
        flash('Website content updated!', 'success')
        return redirect(url_for('admin_content'))
    return render_template('admin/content.html', settings=get_all_settings())

ALLOWED_LOGO_EXTENSIONS = {'png', 'jpg', 'jpeg'}

def save_logo_asset(key, image_bytes):
    row = SiteAsset.query.get(key)
    if row:
        row.data = image_bytes
        row.mimetype = 'image/png'
    else:
        db.session.add(SiteAsset(key=key, data=image_bytes, mimetype='image/png'))

@app.route('/admin/logo', methods=['POST'])
@admin_required
def admin_upload_logo():
    import io
    file = request.files.get('logo')
    if not file or file.filename == '':
        flash('Please choose an image file to upload.', 'error')
        return redirect(url_for('admin_content'))
    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        flash('Logo must be a PNG or JPG image.', 'error')
        return redirect(url_for('admin_content'))

    try:
        from PIL import Image
        img = Image.open(file.stream).convert('RGBA')

        full_buf = io.BytesIO()
        img.save(full_buf, format='PNG')
        save_logo_asset('logo_full', full_buf.getvalue())

        medium_buf = io.BytesIO()
        img.resize((500, 500)).save(medium_buf, format='PNG')
        save_logo_asset('logo_medium', medium_buf.getvalue())

        small_buf = io.BytesIO()
        img.resize((200, 200)).save(small_buf, format='PNG')
        save_logo_asset('logo_small', small_buf.getvalue())
    except Exception:
        # PIL not available or conversion failed — store the raw upload as-is for all three sizes
        file.stream.seek(0)
        raw_bytes = file.read()
        save_logo_asset('logo_full', raw_bytes)
        save_logo_asset('logo_medium', raw_bytes)
        save_logo_asset('logo_small', raw_bytes)

    db.session.commit()

    flash('Logo updated! It may take a minute to appear everywhere due to browser caching.', 'success')
    return redirect(url_for('admin_content'))

@app.route('/logo/<size>')
def serve_logo(size):
    from flask import Response, send_from_directory
    key_map = {'full': 'logo_full', 'medium': 'logo_medium', 'small': 'logo_small'}
    fallback_map = {'full': 'logo.png', 'medium': 'logo-medium.png', 'small': 'logo-small.png'}
    if size not in key_map:
        return '', 404

    asset = SiteAsset.query.get(key_map[size])
    if asset:
        response = Response(asset.data, mimetype=asset.mimetype or 'image/png')
        response.headers['Cache-Control'] = 'public, max-age=300'
        return response

    # No custom logo uploaded yet — serve the bundled default from static/images
    images_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'images')
    return send_from_directory(images_dir, fallback_map[size])

@app.route('/admin/messages')
@admin_required
def admin_messages():
    messages = ContactMessage.query.order_by(ContactMessage.created_at.desc()).all()
    return render_template('admin/messages.html', messages=messages)

@app.route('/admin/messages/read/<int:mid>')
@admin_required
def admin_read_message(mid):
    msg = ContactMessage.query.get_or_404(mid)
    msg.read = True
    db.session.commit()
    return redirect(url_for('admin_messages'))

@app.route('/admin/messages/delete/<int:mid>')
@admin_required
def admin_delete_message(mid):
    msg = ContactMessage.query.get_or_404(mid)
    db.session.delete(msg)
    db.session.commit()
    flash('Message deleted.', 'success')
    return redirect(url_for('admin_messages'))

def initialize_database():
    """Safely initializes the database on startup.

    RESET_DB is designed to be safe to forget about: it only wipes data the FIRST
    time a given value is seen. If left in Render's environment variables after
    a sleep/wake restart or redeploy, it will NOT wipe data again — because the
    same value was already 'used'. To intentionally reset again in future, set
    RESET_DB to a new/different value (e.g. '2', 'reset-aug-2026', etc).
    """
    reset_flag = os.environ.get('RESET_DB', '').strip()
    db.create_all()  # ensure tables exist so we can safely check the marker below

    if reset_flag:
        already_applied = False
        try:
            marker = SiteSetting.query.get('_last_reset_token')
            already_applied = marker is not None and marker.value == reset_flag
        except Exception:
            already_applied = False

        if not already_applied:
            db.drop_all()
            db.create_all()
            db.session.add(SiteSetting(key='_last_reset_token', value=reset_flag))
            db.session.commit()

    seed_products()
    seed_admin()
    seed_settings()

if __name__ == '__main__':
    with app.app_context():
        initialize_database()
    app.run(debug=True)

# Runs under Gunicorn on Render.com
with app.app_context():
    initialize_database()
