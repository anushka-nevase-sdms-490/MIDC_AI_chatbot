import os
import sys
import re
import base64
import io
import json
import uuid
import requests
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory, render_template_string
from flask_cors import CORS
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
import fitz
from openai import OpenAI
from pymongo import MongoClient
import traceback
from werkzeug.security import generate_password_hash, check_password_hash
from bson import ObjectId

# Load .env
env_file = os.path.join(os.path.dirname(__file__), '.env')
if os.path.exists(env_file):
    with open(env_file, 'r') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                if '=' in line:
                    key, value = line.split('=', 1)
                    os.environ[key.strip()] = value.strip()
    print("✅ .env file loaded")

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")
MONGODB_URI = os.environ.get("MONGODB_URI")

if not GITHUB_TOKEN:
    print("❌ GITHUB_TOKEN not found")
    sys.exit(1)

FRONTEND_BUILD = os.path.join(os.path.dirname(__file__), '..', 'frontend', 'build')
app = Flask(__name__, static_folder=FRONTEND_BUILD, static_url_path='/')
app.secret_key = os.urandom(24)
CORS(app)

# --- Flask-Login for Admin ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'admin_login'

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD_HASH = generate_password_hash("admin123")

class AdminUser(UserMixin):
    def __init__(self, id):
        self.id = id

@login_manager.user_loader
def load_user(user_id):
    if user_id == ADMIN_USERNAME:
        return AdminUser(user_id)
    return None

# --- MongoDB ---
USE_MONGODB = False
documents_collection = None
feedback_collection = None
admin_collection = None
callback_collection = None

if MONGODB_URI:
    try:
        mongo_client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        mongo_client.admin.command('ping')
        db = mongo_client['midc_chatbot']
        documents_collection = db['documents']
        feedback_collection = db['feedback']
        admin_collection = db['admin_queries']
        callback_collection = db['callback_requests']
        USE_MONGODB = True
        print("✅ MongoDB Connected")
    except Exception as e:
        print(f"⚠️ MongoDB: {e}")

# --- OpenAI Client ---
client = OpenAI(
    base_url="https://models.inference.ai.azure.com",
    api_key=GITHUB_TOKEN,
    timeout=60.0,
    max_retries=2
)

MODEL = "gpt-4o"
uploaded_documents = {}

# --- MIDC Pune Data ---
MIDC_PUNE_ZONES = [
    "Chakan", "Hinjewadi", "Pimpri-Chinchwad", "Bhosari", "Talegaon",
    "Ranjangoan", "Khed", "Shirwal", "Lonikand", "Moshi"
]

# --- Clean System Prompt for Structured Output ---
SYSTEM_PROMPT = (
    "You are MIDC AI Saarthi, an expert assistant for MIDC Pune Division.\n\n"
    "RESPONSE FORMATTING RULES:\n"
    "1. Use ## for main section headers\n"
    "2. Use **bold** for important terms and sub-headers\n"
    "3. Use numbered lists (1., 2., 3.) for steps/processes\n"
    "4. Use bullet points (•) for key points\n"
    "5. Use --- for section separators\n"
    "6. Keep paragraphs short and readable\n"
    "7. Include relevant links inline\n"
    "8. Use clear, professional language\n\n"
    "Respond in the user's language (English, Hindi, or Marathi)."
)

def get_midc_links(topic):
    """Generate relevant MIDC links."""
    topic_lower = topic.lower()
    link_map = {
        "land": "https://www.midcindia.org/en/land-allotment",
        "plot": "https://www.midcindia.org/en/land-allotment",
        "rate": "https://www.midcindia.org/en/land-rates",
        "subsidy": "https://www.midcindia.org/en/incentives",
        "chakan": "https://www.midcindia.org/en/pune-division/chakan",
        "hinjewadi": "https://www.midcindia.org/en/pune-division/hinjewadi",
        "pimpri": "https://www.midcindia.org/en/pune-division/pimpri-chinchwad",
        "application": "https://www.midcindia.org/Pages/ApplyOnline",
        "general": "https://www.midcindia.org/en/home",
        "pune": "https://www.midcindia.org/en/pune-division"
    }
    for key, url in link_map.items():
        if key in topic_lower:
            return url
    return link_map["general"]

def process_pdf(file_bytes):
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        text = ""
        for page in doc:
            text += page.get_text()
        doc.close()
        return text.strip()
    except Exception as e:
        return f"Error: {str(e)}"

def get_chat_response(messages):
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.7,
            max_tokens=1500
        )
        return response.choices[0].message.content
    except Exception as e:
        return f"⚠️ Error: {str(e)}"

def detect_language(text):
    if re.search(r'[\u0900-\u097F]', text):
        return 'hi'
    return 'en'

# --- Voice ---
try:
    from gtts import gTTS
    VOICE_AVAILABLE = True
except ImportError:
    VOICE_AVAILABLE = False

def text_to_speech(text, language='en'):
    if not VOICE_AVAILABLE:
        return None
    try:
        lang_map = {'en': 'en', 'hi': 'hi', 'mr': 'mr'}
        tts = gTTS(text=text[:500], lang=lang_map.get(language, 'en'), slow=False)
        audio_buffer = io.BytesIO()
        tts.write_to_fp(audio_buffer)
        audio_buffer.seek(0)
        return base64.b64encode(audio_buffer.read()).decode('utf-8')
    except Exception:
        return None

# --- Routes ---
@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve(path):
    if path and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    return send_from_directory(app.static_folder, 'index.html')

@app.route('/api/chat', methods=['POST'])
def chat():
    try:
        data = request.json
        user_message = data.get('message', '')
        language = data.get('language', 'en')
        zone = data.get('zone', '')

        if not user_message:
            return jsonify({"error": "Message required"}), 400

        print(f"📩 Received: {user_message[:100]}...")

        # Get document context
        all_docs = {}
        if USE_MONGODB and documents_collection is not None:
            try:
                docs = list(documents_collection.find({}).sort("uploaded_at", -1).limit(1))
                for doc in docs:
                    filename = doc.get("filename", "unknown")
                    content = doc.get("content", "")
                    if content and len(content) > 10:
                        all_docs[filename] = content
            except Exception as e:
                print(f"⚠️ MongoDB read error: {e}")
                if uploaded_documents:
                    latest = list(uploaded_documents.items())[-1]
                    all_docs = {latest[0]: latest[1]}
        else:
            if uploaded_documents:
                latest = list(uploaded_documents.items())[-1]
                all_docs = {latest[0]: latest[1]}

        context = None
        if all_docs:
            doc_texts = []
            for filename, content in all_docs.items():
                doc_texts.append(f"Document: {filename}\n{content[:4000]}")
            context = "\n\n".join(doc_texts)

        zone_context = f"User is interested in zone: {zone}" if zone else ""

        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        
        if zone_context:
            messages.append({"role": "system", "content": zone_context})
        if context:
            messages.append({
                "role": "system",
                "content": f"Use this document content:\n\n{context}"
            })
        messages.append({"role": "user", "content": user_message})

        reply = get_chat_response(messages)
        
        # Clean up formatting
        reply = re.sub(r'\*\*\*', '**', reply)
        reply = re.sub(r'___', '', reply)
        reply = re.sub(r'```', '', reply)
        
        # Ensure proper spacing
        reply = re.sub(r'\n{3,}', '\n\n', reply)

        midc_link = get_midc_links(user_message)
        if zone:
            zone_link = get_midc_links(zone)
            if zone_link != midc_link:
                midc_link = zone_link

        audio_base64 = text_to_speech(reply[:500], language)

        # Store admin query
        if USE_MONGODB and admin_collection is not None:
            admin_collection.insert_one({
                "query": user_message,
                "response": reply,
                "zone": zone,
                "language": language,
                "timestamp": datetime.now(),
                "resolved": False,
                "user_contact": None
            })

        return jsonify({
            "response": reply,
            "audio": audio_base64,
            "midc_link": midc_link
        })
    except Exception as e:
        print(f"❌ Chat error: {e}")
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

@app.route('/api/upload_pdf', methods=['POST'])
def upload_pdf():
    try:
        if 'pdf' not in request.files:
            return jsonify({"error": "No PDF uploaded"}), 400

        file = request.files['pdf']
        if file.filename == '':
            return jsonify({"error": "No file selected"}), 400

        if not file.filename.lower().endswith('.pdf'):
            return jsonify({"error": "Please upload a PDF"}), 400

        filename = file.filename
        file_bytes = file.read()

        if not file_bytes:
            return jsonify({"error": "Empty file"}), 400

        pdf_text = process_pdf(file_bytes)

        if "Error" in pdf_text or not pdf_text or len(pdf_text.strip()) < 10:
            return jsonify({"error": f"Could not read PDF: {pdf_text}"}), 400

        if USE_MONGODB and documents_collection is not None:
            try:
                documents_collection.delete_many({})
                documents_collection.insert_one({
                    "filename": filename,
                    "content": pdf_text,
                    "uploaded_at": datetime.now()
                })
                print(f"📄 Stored in MongoDB ({len(pdf_text)} chars)")
            except Exception as e:
                print(f"⚠️ MongoDB storage error: {e}")
                uploaded_documents.clear()
                uploaded_documents[filename] = pdf_text
        else:
            uploaded_documents.clear()
            uploaded_documents[filename] = pdf_text

        return jsonify({
            "status": "success",
            "message": f"✅ '{filename}' uploaded successfully!",
            "characters": len(pdf_text)
        })
    except Exception as e:
        print(f"❌ Upload error: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/callback', methods=['POST'])
def request_callback():
    """Handle callback request from user."""
    try:
        data = request.json
        name = data.get('name', '').strip()
        phone = data.get('phone', '').strip()
        message = data.get('message', '').strip()

        if not name or not phone:
            return jsonify({"error": "Name and phone are required"}), 400

        callback_data = {
            "name": name,
            "phone": phone,
            "message": message,
            "status": "pending",
            "created_at": datetime.now(),
            "updated_at": datetime.now()
        }

        if USE_MONGODB and callback_collection is not None:
            result = callback_collection.insert_one(callback_data)
            callback_data['_id'] = str(result.inserted_id)
        else:
            print(f"📞 Callback request: {callback_data}")

        return jsonify({
            "status": "success",
            "message": "Callback request submitted successfully! Our team will contact you shortly.",
            "data": callback_data
        })
    except Exception as e:
        print(f"❌ Callback error: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/feedback', methods=['POST'])
def submit_feedback():
    try:
        data = request.json
        feedback_type = data.get('feedback_type')
        message_id = data.get('message_id', '')
        user_details = data.get('user_details', {})

        feedback_data = {
            "message_id": message_id,
            "feedback_type": feedback_type,
            "user_details": user_details,
            "timestamp": datetime.now()
        }

        if USE_MONGODB and feedback_collection is not None:
            feedback_collection.insert_one(feedback_data)
        else:
            print(f"📝 Feedback: {feedback_data}")

        return jsonify({"status": "success", "message": "Thank you for your feedback!"})
    except Exception as e:
        print(f"❌ Feedback error: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/zones', methods=['GET'])
def get_zones():
    return jsonify({"zones": MIDC_PUNE_ZONES})

@app.route('/api/test', methods=['GET'])
def test():
    return jsonify({"status": "success", "message": "MIDC AI Saarthi is running!"})

# --- Admin Routes ---
@app.route('/admin', methods=['GET'])
def admin_login_page():
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>MIDC AI Saarthi - Admin</title>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            * { margin:0; padding:0; box-sizing:border-box; }
            body {
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
                min-height: 100vh;
                display: flex;
                justify-content: center;
                align-items: center;
                padding: 20px;
            }
            .login-container {
                background: white;
                border-radius: 24px;
                padding: 40px;
                width: 100%;
                max-width: 400px;
                box-shadow: 0 30px 60px rgba(0,0,0,0.5);
            }
            .login-container h1 { color: #1a1a2e; font-size: 28px; margin-bottom: 5px; }
            .login-container p { color: #666; font-size: 14px; margin-bottom: 25px; }
            .form-group { margin-bottom: 15px; }
            .form-group label { display: block; font-weight: 600; font-size: 14px; color: #333; margin-bottom: 5px; }
            .form-group input {
                width: 100%;
                padding: 12px 16px;
                border: 2px solid #e0e0e0;
                border-radius: 12px;
                font-size: 14px;
                outline: none;
            }
            .form-group input:focus { border-color: #005BAC; }
            .login-btn {
                width: 100%;
                padding: 14px;
                background: #005BAC;
                color: white;
                border: none;
                border-radius: 12px;
                font-size: 16px;
                font-weight: 600;
                cursor: pointer;
            }
            .login-btn:hover { background: #004a8f; }
            .forgot-link { text-align: center; margin-top: 15px; }
            .forgot-link a { color: #666; text-decoration: none; font-size: 13px; }
            .forgot-link a:hover { color: #005BAC; text-decoration: underline; }
            .default-credentials {
                background: #f8f9fa;
                border-radius: 12px;
                padding: 12px;
                margin-top: 20px;
                text-align: center;
                font-size: 12px;
                color: #666;
            }
            .default-credentials code { background: #e9ecef; padding: 2px 8px; border-radius: 4px; }
        </style>
    </head>
    <body>
        <div class="login-container">
            <h1>🏭 MIDC AI Saarthi</h1>
            <p>Admin Portal - Secure Login</p>
            <form id="loginForm" onsubmit="return handleLogin(event)">
                <div class="form-group">
                    <label>Username</label>
                    <input type="text" id="username" placeholder="Enter username" required>
                </div>
                <div class="form-group">
                    <label>Password</label>
                    <input type="password" id="password" placeholder="Enter password" required>
                </div>
                <button type="submit" class="login-btn">Login</button>
            </form>
            <div class="forgot-link">
                <a href="#" onclick="alert('Please contact system administrator.')">Forgot Password?</a>
            </div>
            <div class="default-credentials">
                Default: <code>admin</code> / <code>admin123</code>
            </div>
        </div>
        <script>
            async function handleLogin(e) {
                e.preventDefault();
                const username = document.getElementById('username').value;
                const password = document.getElementById('password').value;
                try {
                    const response = await fetch('/api/admin/login', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ username, password })
                    });
                    const data = await response.json();
                    if (data.status === 'success') {
                        window.location.href = '/admin/dashboard';
                    } else {
                        alert('Invalid credentials');
                    }
                } catch (error) {
                    alert('Login failed');
                }
                return false;
            }
        </script>
    </body>
    </html>
    ''')

@app.route('/admin/dashboard', methods=['GET'])
@login_required
def admin_dashboard():
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>MIDC AI Saarthi - Admin Dashboard</title>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
        <style>
            * { margin:0; padding:0; box-sizing:border-box; }
            body {
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                background: #f8f9fa;
                min-height: 100vh;
                padding: 20px;
            }
            .header {
                background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
                color: white;
                padding: 20px 30px;
                border-radius: 16px;
                margin-bottom: 20px;
                display: flex;
                justify-content: space-between;
                align-items: center;
                flex-wrap: wrap;
                gap: 10px;
            }
            .header h1 { font-size: 24px; }
            .header .logout-btn {
                padding: 10px 20px;
                background: #dc3545;
                color: white;
                border: none;
                border-radius: 8px;
                cursor: pointer;
                font-weight: 600;
            }
            .header .logout-btn:hover { background: #c82333; }
            .tabs {
                display: flex;
                gap: 10px;
                margin-bottom: 20px;
                flex-wrap: wrap;
            }
            .tabs button {
                padding: 10px 24px;
                border: 2px solid #e0e0e0;
                background: white;
                border-radius: 12px;
                cursor: pointer;
                font-weight: 600;
                transition: all 0.3s;
            }
            .tabs button.active {
                border-color: #005BAC;
                background: #005BAC;
                color: white;
            }
            .tabs button:hover:not(.active) { border-color: #005BAC; }
            .tab-content { display: none; }
            .tab-content.active { display: block; }
            .stats-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
                gap: 15px;
                margin-bottom: 20px;
            }
            .stat-card {
                background: white;
                border-radius: 16px;
                padding: 20px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.05);
            }
            .stat-card .number { font-size: 32px; font-weight: 700; }
            .stat-card .number.blue { color: #005BAC; }
            .stat-card .number.green { color: #28a745; }
            .stat-card .number.yellow { color: #ffc107; }
            .stat-card .number.purple { color: #6f42c1; }
            .stat-card .number.red { color: #dc3545; }
            .stat-card .label { color: #666; font-size: 14px; margin-top: 5px; }
            .charts-row {
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 20px;
                margin-bottom: 20px;
            }
            .chart-box {
                background: white;
                border-radius: 16px;
                padding: 20px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.05);
            }
            .chart-box h3 { margin-bottom: 15px; color: #333; }
            .queries-section, .callback-section {
                background: white;
                border-radius: 16px;
                padding: 20px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.05);
                margin-bottom: 20px;
            }
            .queries-section h3, .callback-section h3 { margin-bottom: 15px; color: #333; }
            .query-item, .callback-item {
                padding: 15px;
                border-bottom: 1px solid #eee;
                display: flex;
                justify-content: space-between;
                align-items: start;
                flex-wrap: wrap;
                gap: 10px;
            }
            .query-item:last-child, .callback-item:last-child { border-bottom: none; }
            .q-text { font-weight: 500; }
            .q-meta { font-size: 12px; color: #666; margin-top: 5px; }
            .q-meta span { margin-right: 15px; }
            .status-badge {
                padding: 4px 12px;
                border-radius: 20px;
                font-size: 12px;
                font-weight: 600;
            }
            .status-badge.resolved { background: #d4edda; color: #155724; }
            .status-badge.pending { background: #fff3cd; color: #856404; }
            .status-badge.completed { background: #d4edda; color: #155724; }
            .resolve-btn, .complete-btn {
                padding: 6px 16px;
                background: #005BAC;
                color: white;
                border: none;
                border-radius: 8px;
                cursor: pointer;
                font-size: 12px;
            }
            .resolve-btn:hover, .complete-btn:hover { background: #004a8f; }
            .delete-btn {
                padding: 6px 16px;
                background: #dc3545;
                color: white;
                border: none;
                border-radius: 8px;
                cursor: pointer;
                font-size: 12px;
                margin-left: 5px;
            }
            .delete-btn:hover { background: #c82333; }
            .user-contact {
                background: #e8f3ff;
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 12px;
                color: #005BAC;
                display: inline-block;
                margin-top: 5px;
            }
            .callback-status {
                padding: 4px 12px;
                border-radius: 20px;
                font-size: 12px;
                font-weight: 600;
            }
            .callback-status.pending { background: #fff3cd; color: #856404; }
            .callback-status.contacted { background: #d4edda; color: #155724; }
            .callback-status.completed { background: #cce5ff; color: #004085; }
            @media (max-width: 768px) {
                .charts-row { grid-template-columns: 1fr; }
                .header { flex-direction: column; text-align: center; }
            }
        </style>
    </head>
    <body>
        <div class="header">
            <div>
                <h1>🏭 MIDC AI Saarthi - Admin Dashboard</h1>
                <p style="opacity:0.8; font-size:14px;">Monitor queries and manage callback requests</p>
            </div>
            <button class="logout-btn" onclick="logout()">Logout</button>
        </div>

        <div class="tabs">
            <button class="active" onclick="showTab('dashboard')">📊 Dashboard</button>
            <button onclick="showTab('queries')">📋 Queries</button>
            <button onclick="showTab('callbacks')">📞 Callbacks</button>
        </div>

        <!-- Dashboard Tab -->
        <div id="tab-dashboard" class="tab-content active">
            <div class="stats-grid" id="statsGrid">
                <div class="stat-card">
                    <div class="number blue" id="totalQueries">0</div>
                    <div class="label">Total Queries</div>
                </div>
                <div class="stat-card">
                    <div class="number green" id="resolvedQueries">0</div>
                    <div class="label">Resolved</div>
                </div>
                <div class="stat-card">
                    <div class="number yellow" id="pendingQueries">0</div>
                    <div class="label">Pending</div>
                </div>
                <div class="stat-card">
                    <div class="number purple" id="callbacks">0</div>
                    <div class="label">Callback Requests</div>
                </div>
            </div>

            <div class="charts-row">
                <div class="chart-box">
                    <h3>📊 Queries by Zone</h3>
                    <canvas id="zoneChart" height="200"></canvas>
                </div>
                <div class="chart-box">
                    <h3>📈 Query Status</h3>
                    <canvas id="statusChart" height="200"></canvas>
                </div>
            </div>
        </div>

        <!-- Queries Tab -->
        <div id="tab-queries" class="tab-content">
            <div class="queries-section">
                <h3>📋 All User Queries</h3>
                <div id="queriesList"></div>
            </div>
        </div>

        <!-- Callbacks Tab -->
        <div id="tab-callbacks" class="tab-content">
            <div class="callback-section">
                <h3>📞 Callback Requests</h3>
                <div id="callbacksList"></div>
            </div>
        </div>

        <script>
            let zoneChart = null;
            let statusChart = null;

            function showTab(tab) {
                document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
                document.querySelectorAll('.tabs button').forEach(el => el.classList.remove('active'));
                document.getElementById('tab-' + tab).classList.add('active');
                document.querySelector(`.tabs button[onclick="showTab('${tab}')"]`).classList.add('active');
                if (tab === 'dashboard') loadDashboard();
                if (tab === 'queries') loadQueries();
                if (tab === 'callbacks') loadCallbacks();
            }

            async function loadDashboard() {
                try {
                    const statsRes = await fetch('/api/admin/stats');
                    const stats = await statsRes.json();
                    document.getElementById('totalQueries').textContent = stats.total_queries || 0;
                    document.getElementById('resolvedQueries').textContent = stats.resolved || 0;
                    document.getElementById('pendingQueries').textContent = stats.pending || 0;
                    document.getElementById('callbacks').textContent = stats.callbacks || 0;

                    const zones = stats.zones || {};
                    const zoneLabels = Object.keys(zones);
                    const zoneData = Object.values(zones);

                    if (zoneChart) zoneChart.destroy();
                    zoneChart = new Chart(document.getElementById('zoneChart'), {
                        type: 'bar',
                        data: {
                            labels: zoneLabels.length ? zoneLabels : ['No Data'],
                            datasets: [{
                                label: 'Queries by Zone',
                                data: zoneLabels.length ? zoneData : [0],
                                backgroundColor: '#005BAC',
                                borderRadius: 8
                            }]
                        },
                        options: { responsive: true, plugins: { legend: { display: false } } }
                    });

                    if (statusChart) statusChart.destroy();
                    statusChart = new Chart(document.getElementById('statusChart'), {
                        type: 'doughnut',
                        data: {
                            labels: ['Resolved', 'Pending'],
                            datasets: [{
                                data: [stats.resolved || 0, stats.pending || 0],
                                backgroundColor: ['#28a745', '#ffc107'],
                                borderWidth: 0
                            }]
                        },
                        options: { responsive: true, plugins: { legend: { position: 'bottom' } } }
                    });
                } catch (error) { console.error('Error loading dashboard:', error); }
            }

            async function loadQueries() {
                try {
                    const res = await fetch('/api/admin/queries');
                    const data = await res.json();
                    const queries = data.queries || [];
                    const container = document.getElementById('queriesList');
                    if (queries.length === 0) {
                        container.innerHTML = '<p style="color:#666; padding:20px; text-align:center;">No queries yet.</p>';
                        return;
                    }
                    container.innerHTML = queries.slice(0, 50).map(q => `
                        <div class="query-item">
                            <div style="flex:1;">
                                <div class="q-text">${q.query}</div>
                                <div class="q-meta">
                                    <span>📍 ${q.zone || 'All'}</span>
                                    <span>🌐 ${q.language || 'en'}</span>
                                    <span>🕐 ${new Date(q.timestamp).toLocaleString()}</span>
                                    ${q.user_contact ? `<span class="user-contact">📞 ${q.user_contact.name} - ${q.user_contact.phone}</span>` : ''}
                                </div>
                            </div>
                            <div style="text-align:right;">
                                <span class="status-badge ${q.resolved ? 'resolved' : 'pending'}">
                                    ${q.resolved ? '✅ Resolved' : '⏳ Pending'}
                                </span>
                                ${!q.resolved ? `<button class="resolve-btn" onclick="resolveQuery('${q._id}')">Resolve</button>` : ''}
                            </div>
                        </div>
                    `).join('');
                } catch (error) { console.error('Error loading queries:', error); }
            }

            async function loadCallbacks() {
                try {
                    const res = await fetch('/api/admin/callbacks');
                    const data = await res.json();
                    const callbacks = data.callbacks || [];
                    const container = document.getElementById('callbacksList');
                    if (callbacks.length === 0) {
                        container.innerHTML = '<p style="color:#666; padding:20px; text-align:center;">No callback requests yet.</p>';
                        return;
                    }
                    container.innerHTML = callbacks.map(c => `
                        <div class="callback-item">
                            <div style="flex:1;">
                                <div class="q-text">📞 ${c.name}</div>
                                <div class="q-meta">
                                    <span>📱 ${c.phone}</span>
                                    <span>📝 ${c.message || 'No message'}</span>
                                    <span>🕐 ${new Date(c.created_at).toLocaleString()}</span>
                                    <span>Status: <span class="callback-status ${c.status}">${c.status}</span></span>
                                </div>
                            </div>
                            <div>
                                ${c.status === 'pending' ? `
                                    <button class="complete-btn" onclick="updateCallback('${c._id}', 'contacted')">Contacted</button>
                                ` : ''}
                                ${c.status === 'contacted' ? `
                                    <button class="complete-btn" onclick="updateCallback('${c._id}', 'completed')">Complete</button>
                                ` : ''}
                                <button class="delete-btn" onclick="deleteCallback('${c._id}')">Delete</button>
                            </div>
                        </div>
                    `).join('');
                } catch (error) { console.error('Error loading callbacks:', error); }
            }

            async function resolveQuery(id) {
                try {
                    await fetch(`/api/admin/resolve/${id}`, { method: 'POST' });
                    loadQueries();
                    loadDashboard();
                } catch (error) { alert('Failed to resolve query'); }
            }

            async function updateCallback(id, status) {
                try {
                    await fetch(`/api/admin/callback/${id}`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ status })
                    });
                    loadCallbacks();
                    loadDashboard();
                } catch (error) { alert('Failed to update callback'); }
            }

            async function deleteCallback(id) {
                if (!confirm('Delete this callback request?')) return;
                try {
                    await fetch(`/api/admin/callback/${id}`, { method: 'DELETE' });
                    loadCallbacks();
                    loadDashboard();
                } catch (error) { alert('Failed to delete callback'); }
            }

            async function logout() {
                await fetch('/api/admin/logout', { method: 'POST' });
                window.location.href = '/admin';
            }

            loadDashboard();
            setInterval(() => { loadDashboard(); }, 30000);
        </script>
    </body>
    </html>
    ''')

@app.route('/api/admin/login', methods=['POST'])
def admin_login():
    try:
        data = request.json
        username = data.get('username', '')
        password = data.get('password', '')
        if username == ADMIN_USERNAME and check_password_hash(ADMIN_PASSWORD_HASH, password):
            user = AdminUser(username)
            login_user(user)
            return jsonify({"status": "success", "message": "Login successful"})
        return jsonify({"status": "error", "message": "Invalid credentials"}), 401
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/admin/logout', methods=['POST'])
@login_required
def admin_logout():
    logout_user()
    return jsonify({"status": "success", "message": "Logged out"})

@app.route('/api/admin/queries', methods=['GET'])
@login_required
def admin_queries():
    try:
        if USE_MONGODB and admin_collection is not None:
            queries = list(admin_collection.find({}).sort("timestamp", -1))
            for q in queries:
                q['_id'] = str(q['_id'])
                if 'timestamp' in q:
                    q['timestamp'] = q['timestamp'].isoformat()
            return jsonify({"queries": queries, "count": len(queries)})
        return jsonify({"queries": [], "count": 0})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/admin/resolve/<query_id>', methods=['POST'])
@login_required
def resolve_query(query_id):
    try:
        if USE_MONGODB and admin_collection is not None:
            admin_collection.update_one(
                {"_id": ObjectId(query_id)},
                {"$set": {"resolved": True, "resolved_at": datetime.now()}}
            )
            return jsonify({"status": "success", "message": "Query resolved"})
        return jsonify({"error": "MongoDB not connected"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/admin/callbacks', methods=['GET'])
@login_required
def admin_callbacks():
    try:
        if USE_MONGODB and callback_collection is not None:
            callbacks = list(callback_collection.find({}).sort("created_at", -1))
            for c in callbacks:
                c['_id'] = str(c['_id'])
                if 'created_at' in c:
                    c['created_at'] = c['created_at'].isoformat()
            return jsonify({"callbacks": callbacks, "count": len(callbacks)})
        return jsonify({"callbacks": [], "count": 0})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/admin/callback/<callback_id>', methods=['PUT'])
@login_required
def update_callback(callback_id):
    try:
        data = request.json
        status = data.get('status')
        if USE_MONGODB and callback_collection is not None:
            callback_collection.update_one(
                {"_id": ObjectId(callback_id)},
                {"$set": {"status": status, "updated_at": datetime.now()}}
            )
            return jsonify({"status": "success", "message": "Callback updated"})
        return jsonify({"error": "MongoDB not connected"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/admin/callback/<callback_id>', methods=['DELETE'])
@login_required
def delete_callback(callback_id):
    try:
        if USE_MONGODB and callback_collection is not None:
            callback_collection.delete_one({"_id": ObjectId(callback_id)})
            return jsonify({"status": "success", "message": "Callback deleted"})
        return jsonify({"error": "MongoDB not connected"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/admin/stats', methods=['GET'])
@login_required
def admin_stats():
    try:
        stats = {"total_queries": 0, "resolved": 0, "pending": 0, "callbacks": 0, "zones": {}}
        if USE_MONGODB and admin_collection is not None:
            total = admin_collection.count_documents({})
            stats["total_queries"] = total
            stats["resolved"] = admin_collection.count_documents({"resolved": True})
            stats["pending"] = total - stats["resolved"]
            zones = admin_collection.aggregate([
                {"$group": {"_id": "$zone", "count": {"$sum": 1}}}
            ])
            for z in zones:
                stats["zones"][z["_id"] or "Unknown"] = z["count"]
        if USE_MONGODB and callback_collection is not None:
            stats["callbacks"] = callback_collection.count_documents({})
        return jsonify(stats)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    print("=" * 60)
    print("🚀 Starting MIDC AI Saarthi")
    print(f"🧠 Model: {MODEL}")
    print(f"💾 MongoDB: {'Enabled' if USE_MONGODB else 'Disabled'}")
    print(f"🎤 Voice: {'Available' if VOICE_AVAILABLE else 'Not available'}")
    print("📍 Zones: Pune Division")
    print("🌐 http://localhost:5000")
    print("🔐 Admin: http://localhost:5000/admin (admin/admin123)")
    print("=" * 60)
    app.run(host='0.0.0.0', port=5000, debug=True)
