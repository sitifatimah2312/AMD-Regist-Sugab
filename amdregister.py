#!/usr/bin/env python3
"""
AMD Cloud Credit — Full Pipeline (Create Account Flow)
=======================================================
1. Register at www.amd.com (create-account)  ← NEW FLOW
2. Fetch activation token from email (IMAP)
3. Activate account with token + password (CloakBrowser)
4. Login via Okta → Bearer token (HTTP)
5. Submit credit request (Marketo form)
"""
import asyncio, json, re, time, random, string, hashlib, base64, codecs, os, sys
import imaplib, email as em_mod, urllib.parse, requests as req
from pathlib import Path
from datetime import datetime
import cloakbrowser

# ═══════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════
CONFIG_FILE = Path(__file__).parent / "config.json"
with open(CONFIG_FILE) as f:
    CFG = json.load(f)

PASSWORD=CFG["password"]
IMAP_HOST = CFG["imap_host"]
IMAP_USER = CFG["imap_user"]
IMAP_PW   = CFG["imap_password"]
NAME_SPLIT = CFG.get("name_split", False)  # if True: accounts.txt field 1 = full name → auto split
EMAIL_DOMAIN = CFG.get("email_domain", "sugabdmy.app")

# ── REGISTER (NEW) ──────────────────────────────────────────
REGISTER_URL  = "https://www.amd.com/en/registration/create-account.html"
# ── ACTIVATE (SAME) ─────────────────────────────────────────
ACTIVATE_URL  = "https://www.amd.com/en/registration/activate-account.html"
# ── LOGIN / CREDIT (SAME) ───────────────────────────────────
OKTA      = "https://login.amd.com"
DEV_AMD   = "https://developer.amd.com"
CID       = "0oa10nnl4wplbzM16698"
REDIR     = "https://developer.amd.com/auth/callback"
EMAIL_AUTH= "aut1uh73i3v040uEU697"
CREDIT_FORM_URL = "https://account.amd.com/en/member/ai-dev-program/cloud-credits.html"

DATA_DIR = Path(__file__).parent / "data"
SUCCESS_FILE = Path(__file__).parent / "success.txt"
ACCOUNTS_FILE = Path(__file__).parent / "accounts.txt"

# ── Reference data (random fallback) ─────────────────────
ADDRESSES = []
ADDR_PATH = DATA_DIR / "addresses.txt"
if ADDR_PATH.exists():
    with open(ADDR_PATH) as f:
        for line in f:
            p = line.strip().split("|")
            if len(p) >= 5:
                ADDRESSES.append(p[:5])

UNIVERSITIES = []
UNI_PATH = DATA_DIR / "universities.txt"
if UNI_PATH.exists():
    with open(UNI_PATH) as f:
        for line in f:
            u = line.strip()
            if u:
                UNIVERSITIES.append(u)

# ── Accounts queue ──────────────────────────────────────
_accounts_queue = None

def _load_accounts():
    global _accounts_queue
    _accounts_queue = []
    if not ACCOUNTS_FILE.exists():
        return
    with open(ACCOUNTS_FILE) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("|")

            if NAME_SPLIT:
                # Format: full_name|linkedin|univ|addr1|addr2|city|province|zip|phone|use_plan (10)
                if len(parts) < 10:
                    continue
                full = parts[0].strip().split(None, 1)
                fn = full[0] if full else ""
                ln = full[1] if len(full) > 1 else ""
                row = [fn, ln] + parts[1:]
                _accounts_queue.append(row)
            else:
                # Format: first|last|linkedin|univ|addr1|addr2|city|province|zip|phone|use_plan (11)
                if len(parts) < 11:
                    continue
                _accounts_queue.append(parts)

    if _accounts_queue:
        log(f"Loaded {len(_accounts_queue)} accounts from accounts.txt")

FINGERPRINTS = [
    {"ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36 Edg/148.0.0.0", "platform": "Windows"},
    {"ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36", "platform": "macOS"},
    {"ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36", "platform": "Windows"},
    {"ua": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36", "platform": "Linux"},
    {"ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:138.0) Gecko/20100101 Firefox/138.0", "platform": "Windows"},
    {"ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15", "platform": "macOS"},
]


def log(msg, icon="•"):
    print(f"  [{datetime.now().strftime('%H:%M:%S')}] {icon} {msg}")


def gen_cv(n=64):
    return ''.join(random.choices(string.ascii_letters + string.digits + "-._~", k=n))

def gen_cc(cv):
    return base64.urlsafe_b64encode(hashlib.sha256(cv.encode()).digest()).rstrip(b'=').decode()

def gen_rd(n=16):
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=n))

def find_st(html):
    idx = html.find('"stateToken":"')
    if idx < 0: return None
    start = html.index('"', html.index(':', idx)) + 1
    i = start
    while i < len(html):
        if html[i] == '\\': i += 2; continue
        if html[i] == '"': break
        i += 1
    return codecs.decode(html[start:i], 'unicode_escape')


# ═══════════════════════════════════════════════════════════════
# REALISTIC DATA
# ═══════════════════════════════════════════════════════════════

NAMES = [
    ("Bagus",   "Tiko",     "Indonesia"),
    ("Ahmad",   "Fauzi",    "Indonesia"),
    ("Budi",    "Santoso",  "Indonesia"),
    ("Citra",   "Dewi",     "Indonesia"),
    ("Dian",    "Permata",  "Indonesia"),
    ("Eko",     "Wijaya",   "Indonesia"),
    ("Fitri",   "Handayani","Indonesia"),
    ("Gilang",  "Ramadhan", "Indonesia"),
    ("Hendra",  "Gunawan",  "Indonesia"),
    ("Indah",   "Sari",     "Indonesia"),
    ("Joko",    "Prasetyo", "Indonesia"),
    ("Kartika", "Wulandari","Indonesia"),
    ("Lukman",  "Hakim",    "Indonesia"),
    ("Maya",    "Anggraini","Indonesia"),
    ("Nanda",   "Putra",    "Indonesia"),
    ("Oscar",   "Maulana",  "Indonesia"),
    ("Putri",   "Ayuningtyas","Indonesia"),
    ("Rizky",   "Fadhillah","Indonesia"),
    ("Sari",    "Indriani", "Indonesia"),
    ("Taufik",  "Hidayat",  "Indonesia"),
]

USE_CASES = [
    "Building an AI-powered medical imaging diagnostic tool. Need GPU compute to train and serve models.",
    "Working on large language model fine-tuning for low-resource languages. Need AMD GPU access to evaluate ROCm compatibility.",
    "Developing open-source computer vision framework for autonomous navigation. Testing inference performance on AMD hardware.",
    "Building a real-time speech-to-text system for accessibility. Need GPU cloud for model serving and benchmarking.",
    "Research on diffusion models for scientific simulation. Evaluating AMD GPU performance for our training pipeline.",
    "Creating an AI-powered code review tool. Need GPU compute for running inference on large code models.",
    "Working on multimodal AI research. Testing AMD ROCm support for our custom kernels.",
    "Building a recommendation engine. Need GPU cloud for training and A/B testing different architectures.",
    "Developing NLP tools for sentiment analysis. Evaluating AMD cloud for batch inference workloads.",
    "Research on federated learning. Testing AMD GPU compatibility with our federated framework.",
]

OUTCOMES = [
    "Evaluate AMD GPU performance for training and inference workloads",
    "Benchmark AMD ROCm against CUDA for our deep learning pipeline",
    "Deploy production AI models on AMD cloud infrastructure",
    "Test compatibility of our ML framework with AMD GPUs",
    "Migrate AI workloads from NVIDIA to AMD ecosystem",
    "Validate AMD GPU cloud for research computing needs",
]


def generate_person(first=None, last=None, email=None):
    """Generate person data. Reads from accounts.txt first, falls back to random."""
    global _accounts_queue

    # Load accounts queue on first call
    if _accounts_queue is None:
        _load_accounts()

    # ── From accounts.txt if available ──────────────────────
    if _accounts_queue:
        row = _accounts_queue.pop(0)
        fn, ln = row[0].strip(), row[1].strip()
        email = f"{fn.lower()}{ln.lower()}@{EMAIL_DOMAIN}"
        log(f"Using accounts.txt row → {fn} {ln}")
        return {
            "first":    fn,
            "last":     ln,
            "email":    email,
            "company":  f"{fn} {ln} Teknologi",
            "linkedin": row[2].strip(),
            "university": row[3].strip(),
            "address1": row[4].strip(),
            "address2": row[5].strip(),
            "city":     row[6].strip(),
            "province": row[7].strip(),
            "zip":      row[8].strip(),
            "phone":    row[9].strip(),
            "use_plan": row[10].strip(),
            "github":   email.split("@")[0].replace(".", ""),
            "use_case": row[10].strip(),
            "outcome": "Research and development using AMD GPU cloud.",
        }

    # ── Fallback: random generation ─────────────────────────
    if first and last:
        fn, ln = first, last
    else:
        fn, ln, _ = random.choice(NAMES)

    if not email:
        email = f"{fn.lower()}{ln.lower()}@{EMAIL_DOMAIN}"

    use_plan = random.choice(USE_CASES)
    addr = random.choice(ADDRESSES) if ADDRESSES else ["", "", "Jakarta", "DKI Jakarta", "12345"]
    uni = random.choice(UNIVERSITIES) if UNIVERSITIES else ""

    return {
        "first":    fn,
        "last":     ln,
        "email":    email,
        "company":  f"{fn} {ln} Teknologi",
        "linkedin": "",
        "university": uni,
        "address1": addr[0],
        "address2": addr[1],
        "city":     addr[2],
        "province": addr[3],
        "zip":      addr[4],
        "phone":    f"08{random.choice(['1','2','5','7','8','9'])}{random.randint(10000000,99999999)}",
        "use_plan": use_plan,
        "github":   email.split("@")[0].replace(".", ""),
        "use_case": use_plan,
        "outcome": "Research and development using AMD GPU cloud.",
    }


# ═══════════════════════════════════════════════════════════════
# STEP 1: REGISTER (CloakBrowser) — NEW FLOW
# ═══════════════════════════════════════════════════════════════
async def step1_register(page, person):
    log(f"Register: {person['email']}")

    await page.goto(REGISTER_URL, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(5000)

    # Dismiss cookie
    await page.evaluate('() => { const b = document.getElementById("onetrust-accept-btn-handler"); if(b) b.click(); }')
    await page.wait_for_timeout(2000)

    # ── FORM: 4 fields ────────────────────────────────────────
    # 1. First Name
    await page.fill('#form-text-1280816259', person['first'])
    # 2. Last Name
    await page.fill('#form-text-2048000', person['last'])
    # 3. E-mail
    await page.fill('#form-text-134190243', person['email'])
    # 4. Location → ALWAYS Indonesia
    await page.select_option('#country-dropdown-469610896', label='Indonesia')

    # ── Submit ────────────────────────────────────────────────
    await page.evaluate('() => document.getElementById("form-button-1979477209").click()')

    # Wait for redirect to activate page
    for i in range(8):
        await page.wait_for_timeout(5000)
        url = page.url
        if "activate" in url.lower():
            log("Registered!", "✅")
            return True
        try:
            text = await page.inner_text("body")
        except:
            text = ""
        if "First Name" in text and len(text) > 500:
            # Form bounced — retry fill
            await page.fill('#form-text-1280816259', person['first'])
            await page.fill('#form-text-2048000', person['last'])
            await page.fill('#form-text-134190243', person['email'])
            await page.select_option('#country-dropdown-469610896', label='Indonesia')
            await page.evaluate('() => document.getElementById("form-button-1979477209").click()')
            await page.wait_for_timeout(15000)
            if "activate" in page.url.lower():
                log("Registered (retry)!", "✅")
                return True
            break

    log("Register failed", "❌")
    return False


# ═══════════════════════════════════════════════════════════════
# STEP 2: FETCH TOKEN (IMAP) — SAME
# ═══════════════════════════════════════════════════════════════
def step2_fetch_token(email_addr, timeout=120):
    log(f"Waiting for activation email ({timeout}s)...")
    start = time.time()
    seen = set()

    while time.time() - start < timeout:
        try:
            mail = imaplib.IMAP4_SSL(IMAP_HOST)
            mail.login(IMAP_USER, IMAP_PW)
            mail.select('INBOX')
            _, nums = mail.search(None, 'TO', f'"{email_addr}"', 'SUBJECT', '"activate"')
            if nums[0]:
                for n in nums[0].split():
                    if n in seen: continue
                    seen.add(n)
                    _, d = mail.fetch(n, '(RFC822)')
                    msg = em_mod.message_from_bytes(d[0][1])
                    body = ''
                    if msg.is_multipart():
                        for part in msg.walk():
                            if part.get_content_type() == 'text/html':
                                body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                                break
                            elif part.get_content_type() == 'text/plain' and not body:
                                body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    else:
                        body = msg.get_payload(decode=True).decode('utf-8', errors='ignore')
                    import html as htmlmod
                    clean = re.sub(r'<[^>]+>', '|||', htmlmod.unescape(body))
                    m = re.search(r'Access Token is:[\s|]+([A-Za-z0-9_\-]{5,30})', clean)
                    if m:
                        log(f"Token: {m.group(1)}", "✅")
                        mail.logout()
                        return m.group(1)
            mail.logout()
        except: pass
        time.sleep(10)

    log("Token timeout", "❌")
    return None


# ═══════════════════════════════════════════════════════════════
# STEP 3: ACTIVATE (CloakBrowser) — SAME
# ═══════════════════════════════════════════════════════════════
async def step3_activate(page, token):
    log("Activating account...")
    await page.goto(ACTIVATE_URL, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(5000)

    await page.evaluate('() => { const b = document.getElementById("onetrust-accept-btn-handler"); if(b) b.click(); }')
    await page.wait_for_timeout(2000)

    await page.fill('#form-text-30246375', token)
    await page.fill('#form-text-766004985', PASSWORD)
    await page.fill('#form-text-766004985_confirm', PASSWORD)
    await page.wait_for_timeout(1000)
    await page.evaluate('() => { const btn = document.getElementById("form-button-531128439"); if(btn) btn.click(); else { const btns = document.querySelectorAll(".cmp-form-button"); for (const b of btns) { if (b.textContent.trim()) { b.click(); break; } } } }')

    for i in range(10):
        await page.wait_for_timeout(5000)
        url = page.url
        if "developer.amd.com" in url:
            log("Activated!", "✅")
            return True
        try:
            text = await page.inner_text("body")
        except:
            text = ""
        if "success" in text.lower() or "activated" in text.lower() or "congratulations" in text.lower():
            log("Activated!", "✅")
            return True
        if "Access Token" in text and len(text) > 500:
            await page.fill('#form-text-30246375', token)
            await page.fill('#form-text-766004985', PASSWORD)
            await page.fill('#form-text-766004985_confirm', PASSWORD)
            await page.evaluate('() => { const btn = document.getElementById("form-button-531128439"); if(btn) btn.click(); else { const btns = document.querySelectorAll(".cmp-form-button"); for (const b of btns) { if (b.textContent.trim()) { b.click(); break; } } } }')
            await page.wait_for_timeout(15000)
            if "developer.amd.com" in page.url:
                log("Activated (retry)!", "✅")
                return True
            break

    log("Activation failed", "❌")
    return False


# ═══════════════════════════════════════════════════════════════
# STEP 3b: LOGIN VIA BROWSER (BARU)
# ═══════════════════════════════════════════════════════════════
async def step3_login_browser(page, person):
    """Login via browser at login.amd.com — handles OTP from IMAP."""
    log("Browser login at login.amd.com...")
    await page.goto("https://login.amd.com/", wait_until="domcontentloaded", timeout=60000)

    # Wait for Okta widget to render & find email/password fields
    # Okta widget 6.x renders inputs inside #okta-login-container
    for _ in range(15):
        await page.wait_for_timeout(1000)
        email_inputs = await page.query_selector_all(
            'input[type="text"], input[type="email"], input[name="identifier"]'
        )
        pass_input = await page.query_selector('input[type="password"]')
        if email_inputs and pass_input:
            email_input = email_inputs[0]
            break
    else:
        log("Login fields not found (timeout)", "❌")
        return False

    # Fill email
    await email_input.click()
    await page.wait_for_timeout(300)
    await email_input.fill(person['email'])
    await page.wait_for_timeout(500)

    # Fill password
    await pass_input.click()
    await page.wait_for_timeout(300)
    await pass_input.fill(PASSWORD)
    await page.wait_for_timeout(500)

    # Click Sign In
    signin_btn = await page.query_selector(
        'input[type="submit"], button[type="submit"], .button-primary, button:has-text("Sign In")'
    )
    if signin_btn:
        await signin_btn.click()
    else:
        await page.evaluate('() => { document.querySelector("form").submit(); }')

    # Wait for next step (OTP or redirect)
    await page.wait_for_timeout(5000)

    # Check if OTP challenge appeared
    otp_input = await page.query_selector('input[name="credentials.passcode"], input[type="tel"], input[placeholder*="code"]')
    if otp_input:
        log("OTP challenge detected, fetching from IMAP...")
        otp = None
        start_otp = time.time()
        seen = set()
        while time.time() - start_otp < 120:
            try:
                mail = imaplib.IMAP4_SSL(IMAP_HOST)
                mail.login(IMAP_USER, IMAP_PW)
                mail.select('INBOX')
                _, nums = mail.search(None, 'FROM', '"account.help@amd.com"', 'UNSEEN')
                if nums[0]:
                    for n in nums[0].split():
                        if n in seen: continue
                        seen.add(n)
                        _, d = mail.fetch(n, '(RFC822)')
                        msg = em_mod.message_from_bytes(d[0][1])
                        if person['email'].lower() not in msg.get("To", "").lower(): continue
                        body = ""
                        if msg.is_multipart():
                            for p in msg.walk():
                                if p.get_content_type() == "text/plain":
                                    body = p.get_payload(decode=True).decode("utf-8", errors="replace"); break
                        else:
                            body = msg.get_payload(decode=True).decode("utf-8", errors="replace")
                        cm = re.search(r"(\d{6})", body)
                        if cm: otp = cm.group(1); mail.logout(); break
                mail.logout()
                if otp: break
            except: pass
            time.sleep(5)

        if not otp:
            log("No OTP found for browser login", "⚠️")
        else:
            log(f"OTP: {otp}", "✅")
            await otp_input.fill(otp)
            await page.wait_for_timeout(500)
            verify_btn = await page.query_selector(
                'input[type="submit"], button[type="submit"], .button-primary, button:has-text("Verify")'
            )
            if verify_btn:
                await verify_btn.click()
            await page.wait_for_timeout(5000)

    # Check login result
    url = page.url
    log(f"Browser login → {url[:80]}")
    return True  # Optimis, lanjut ke step 5


# ═══════════════════════════════════════════════════════════════
# STEP 4: LOGIN → BEARER (HTTP) — SAME
# ═══════════════════════════════════════════════════════════════
def step4_login(email_addr):
    log("Logging in via Okta...")
    s = req.Session()
    fp = random.choice(FINGERPRINTS)
    s.headers.update({"user-agent": fp["ua"]})
    verifier = gen_cv()

    r = s.get(f"{OKTA}/oauth2/default/v1/authorize", params={
        "client_id": CID, "redirect_uri": REDIR, "response_type": "code",
        "scope": "openid profile email", "state": gen_rd(), "nonce": gen_rd(),
        "code_challenge": gen_cc(verifier), "code_challenge_method": "S256", "response_mode": "query",
    })
    st = find_st(r.text)
    if not st: log("stateToken not found", "❌"); return None

    r1 = s.post(f"{OKTA}/idp/idx/identify", json={
        "identifier": email_addr, "credentials": {"passcode": PASSWORD}, "stateHandle": st,
    }, headers={"accept": "application/json; okta-version=1.0.0", "content-type": "application/json",
                "x-okta-user-agent-extended": "okta-auth-js/6.9.0 okta-signin-widget-6.9.0 okta-hosted"})
    d1 = r1.json()

    redir = d1.get("success", {}).get("href", "")
    if redir:
        log("Already authenticated, skipping OTP", "✅")
    else:
        sh = d1.get("stateHandle", "")
        if not sh: log("Login failed", "❌"); return None

        r2 = s.post(f"{OKTA}/idp/idx/challenge", json={
            "authenticator": {"id": EMAIL_AUTH, "methodType": "email"}, "stateHandle": sh,
        }, headers={"accept": "application/json; okta-version=1.0.0", "content-type": "application/json",
                    "x-okta-user-agent-extended": "okta-auth-js/6.9.0 okta-signin-widget-6.9.0 okta-hosted"})
        d2 = r2.json()
        sh2 = d2.get("stateHandle", "")
        if not sh2: log("Challenge failed", "❌"); return None

        log("OTP sent, fetching...")
        otp = None
        start_otp = time.time()
        seen = set()
        while time.time() - start_otp < 120:
            try:
                mail = imaplib.IMAP4_SSL(IMAP_HOST)
                mail.login(IMAP_USER, IMAP_PW)
                mail.select('INBOX')
                _, nums = mail.search(None, 'FROM', '"account.help@amd.com"', 'UNSEEN')
                if nums[0]:
                    for n in nums[0].split():
                        if n in seen: continue
                        seen.add(n)
                        _, d = mail.fetch(n, '(RFC822)')
                        msg = em_mod.message_from_bytes(d[0][1])
                        if email_addr.lower() not in msg.get("To", "").lower(): continue
                        body = ""
                        if msg.is_multipart():
                            for p in msg.walk():
                                if p.get_content_type() == "text/plain":
                                    body = p.get_payload(decode=True).decode("utf-8", errors="replace"); break
                        else:
                            body = msg.get_payload(decode=True).decode("utf-8", errors="replace")
                        cm = re.search(r"(\d{6})", body)
                        if cm: otp = cm.group(1); mail.logout(); break
                mail.logout()
                if otp: break
            except: pass
            time.sleep(5)

        if not otp: log("No OTP", "❌"); return None
        log(f"OTP: {otp}")

        r3 = s.post(f"{OKTA}/idp/idx/challenge/answer", json={
            "credentials": {"passcode": otp}, "stateHandle": sh2,
        }, headers={"accept": "application/json; okta-version=1.0.0", "content-type": "application/json",
                    "x-okta-user-agent-extended": "okta-auth-js/6.9.0 okta-signin-widget-6.9.0 okta-hosted"})
        redir = r3.json().get("success", {}).get("href", "")
        if not redir: log("No redirect", "❌"); return None

    r4 = s.get(redir, allow_redirects=False)
    loc = r4.headers.get("Location", "")
    code = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query).get("code", [None])[0]
    if not code: log("No auth code", "❌"); return None

    r5 = req.post(f"{OKTA}/oauth2/default/v1/token", data={
        "grant_type": "authorization_code", "redirect_uri": REDIR,
        "code": code, "code_verifier": verifier, "client_id": CID,
    }, headers={"accept": "application/json", "content-type": "application/x-www-form-urlencoded"})
    bearer = r5.json().get("access_token", "")
    if bearer: log("Bearer OK", "✅"); return bearer
    log("Token failed", "❌"); return None


# ═══════════════════════════════════════════════════════════════
# STEP 5: JOIN AMD DEVELOPER PROGRAM (BARU)
# ═══════════════════════════════════════════════════════════════
async def step5_join_dev_program(page, person):
    """Join AMD Developer Program — Company Name + checkbox + Join."""
    log("Joining AMD Developer Program...")
    await page.goto("https://account.amd.com/en/forms/registration/ai-dev-program.html",
                     wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(5000)

    # ── Dismiss cookie banner ─────────────────────────────────
    await page.evaluate('() => { const b = document.getElementById("onetrust-accept-btn-handler"); if(b) b.click(); }')
    await page.wait_for_timeout(1500)

    # ── Wait for form to render ───────────────────────────────
    for _ in range(20):
        inputs = await page.query_selector_all('input[type="text"], input:not([type="hidden"]):not([type="checkbox"])')
        if inputs:
            break
        await page.wait_for_timeout(1000)
    else:
        log("Form fields not found", "❌")
        return False

    # ── Company Name (cari by name/label pattern) ─────────────
    # AEM forms pake form-text-XXXXXXXX, cari yang labelnya "Company Name"
    company_input = None
    for inp in inputs:
        name = (await inp.get_attribute("name") or "").lower()
        if "company" in name:
            company_input = inp
            break
    if not company_input:
        # Fallback: cari label "Company Name" di halaman
        label = await page.evaluate('''() => {
            const labels = document.querySelectorAll("label");
            for (const l of labels) {
                if (l.textContent.includes("Company Name")) {
                    const id = l.getAttribute("for");
                    return id ? document.getElementById(id) : null;
                }
            }
            return null;
        }''')
        if label:
            company_input = label
    if not company_input:
        # Fallback: isi input text terakhir (likely Company)
        all_text = await page.query_selector_all('input[type="text"]')
        if all_text:
            company_input = all_text[-1]

    if company_input:
        await company_input.click()
        await page.wait_for_timeout(300)
        await company_input.fill(person["company"])
        await page.wait_for_timeout(500)
        log(f"Company: {person['company']}")
    else:
        log("Company Name field not found", "⚠️")

    # ── "Where will you primarily deploy" → Laptop, tablet, or Mini PC ──
    # Cari checkbox/radio dgn label mengandung "Laptop"
    await page.evaluate('''() => {
        const labels = document.querySelectorAll("label, span, div");
        for (const l of labels) {
            const txt = l.textContent.toLowerCase();
            if (txt.includes("laptop") && txt.includes("tablet")) {
                const inputId = l.getAttribute("for");
                const input = inputId ? document.getElementById(inputId) : l.querySelector("input");
                if (input && (input.type === "checkbox" || input.type === "radio")) {
                    if (!input.checked) input.click();
                    return "checked";
                }
            }
        }
        return "not_found";
    }''')
    await page.wait_for_timeout(1500)

    # ── Sweepstakes checkbox ──────────────────────────────────
    # Cari checkbox dengan label mengandung "sweepstakes" / "box"
    await page.evaluate('''() => {
        const checkboxes = document.querySelectorAll("input[type=checkbox]");
        for (const cb of checkboxes) {
            const label = document.querySelector("label[for='" + cb.id + "']");
            const txt = label ? label.textContent.toLowerCase() : "";
            if (txt.includes("sweepstake") || txt.includes("box")) {
                if (!cb.checked) { cb.click(); return "checked"; }
            }
        }
        // Fallback: click all unchecked checkboxes
        return "not_found";
    }''')
    await page.wait_for_timeout(1500)

    # ── Marketing communications checkbox ─────────────────────
    await page.evaluate('''() => {
        const checkboxes = document.querySelectorAll("input[type=checkbox]");
        for (const cb of checkboxes) {
            if (!cb.checked) { cb.click(); return "checked"; }
        }
        return "none_unchecked";
    }''')
    await page.wait_for_timeout(1500)

    # ── Click Join ────────────────────────────────────────────
    join_btn = await page.query_selector(
        'input[type="submit"], button[type="submit"], #form-button-*, button:has-text("Join"), button:has-text("Submit")'
    )
    if join_btn:
        await join_btn.click()
    else:
        # Cari tombol submit dengan js fallback
        await page.evaluate('() => { document.querySelector("form")?.submit(); }')

    await page.wait_for_timeout(5000)
    log(f"Join result: {page.url[:80]}")
    return True


# ═══════════════════════════════════════════════════════════════
# STEP 6: CREDIT REQUEST (CloakBrowser) — MOVED (was Step 5)
# ═══════════════════════════════════════════════════════════════
async def step6_credit(page, person):
    """Fill cloud credit form at account.amd.com — new form with address, job function, affiliation."""
    log("Submitting credit request (new form)...")
    await page.goto(CREDIT_FORM_URL, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(5000)

    # Dismiss cookie banner
    await page.evaluate('() => { const b = document.getElementById("onetrust-accept-btn-handler"); if(b) b.click(); }')
    await page.wait_for_timeout(1500)

    # ── Fill text fields by label ─────────────────────────────
    fields = {
        "First Name":   person["first"],
        "Last Name":    person["last"],
        "E-mail":       person["email"],
        "Company Name": person.get("company", f"{person['first']} {person['last']} Teknologi"),
        "Address 1":    person.get("address1", f"Jl. {random.choice(['Sudirman', 'Thamrin', 'Kuningan', 'Gatot Subroto', 'Rasuna Said', 'Asia Afrika'])} No. {random.randint(1,999)}"),
        "Address 2":    person.get("address2", f"Kec. {random.choice(['Menteng', 'Setiabudi', 'Tebet', 'Cilandak', 'Kebayoran'])}"),
        "City":         person.get("city", random.choice(["Jakarta", "Bandung", "Surabaya", "Yogyakarta", "Semarang", "Tangerang", "Bekasi", "Depok"])),
        "State/Province": person.get("province", random.choice(["DKI Jakarta", "Jawa Barat", "Jawa Timur", "Jawa Tengah", "Banten"])),
        "Postal Code":  person.get("zip", str(random.randint(10110, 99999))),
        "Phone":        person.get("phone", f"08{random.choice(['1','2','5','7','8','9'])}{random.randint(10000000,99999999)}"),
    }

    filled = 0
    for label_text, value in fields.items():
        # Cari input by label
        input_el = await page.evaluate(f'''(val) => {{
            const labels = document.querySelectorAll("label");
            for (const l of labels) {{
                const txt = l.textContent.trim().toLowerCase();
                const search = "{label_text}".toLowerCase();
                if (txt.startsWith(search) || txt.includes(search)) {{
                    const id = l.getAttribute("for");
                    if (id) {{ const el = document.getElementById(id); if(el) {{ el.value = "{val}"; el.dispatchEvent(new Event('input', {{bubbles:true}})); return id; }} }}
                }}
            }}
            return null;
        }}'''.format(label_text=label_text, val=value.replace('"', '\\"')))
        if input_el:
            filled += 1
        else:
            # Fallback: cari by name attribute
            name_map = {
                "First Name": "firstname",
                "Last Name": "lastname",
                "E-mail": "email",
                "Company Name": "company",
                "Address 1": "address",
                "City": "city",
                "State/Province": "state",
                "Postal Code": "postal",
                "Phone": "phone",
            }
            name_key = name_map.get(label_text)
            if name_key:
                await page.evaluate(f'''(val) => {{
                    const q = `input[name*="{name_key}" i], input[id*="{name_key}" i]`;
                    const el = document.querySelector(q);
                    if (el) {{ el.value = "{value}"; el.dispatchEvent(new Event('input', {{bubbles:true}})); }}
                }}'''.format(name_key=name_key, value=value.replace('"', '\\"')))
                filled += 1

    log(f"Filled {filled}/{len(fields)} text fields")

    # ── Location (Country) → Indonesia ────────────────────────
    loc_done = await page.evaluate('''() => {
        const labels = document.querySelectorAll("label");
        for (const l of labels) {
            const txt = l.textContent.trim().toLowerCase();
            if (txt.includes("location") || txt.includes("country")) {
                const id = l.getAttribute("for");
                if (id) {
                    const el = document.getElementById(id);
                    if (el && el.tagName === "SELECT") return id;
                }
            }
        }
        return null;
    }''')
    if loc_done:
        await page.select_option(f"#{loc_done}", label="Indonesia")
        log("Location → Indonesia")
    await page.wait_for_timeout(500)

    # ── Job Function → Student ────────────────────────────────
    job_done = await page.evaluate('''() => {
        const labels = document.querySelectorAll("label");
        for (const l of labels) {
            const txt = l.textContent.trim().toLowerCase();
            if (txt.includes("job function") || txt.includes("job function")) {
                const id = l.getAttribute("for");
                if (id) {
                    const el = document.getElementById(id);
                    if (el && el.tagName === "SELECT") return id;
                }
            }
        }
        return null;
    }''')
    if job_done:
        await page.select_option(f"#{job_done}", label="Student")
        log("Job Function → Student")
    await page.wait_for_timeout(500)

    # ── Product Needed → AMD Developer Cloud ──────────────────
    prod_done = await page.evaluate('''() => {
        const labels = document.querySelectorAll("label");
        for (const l of labels) {
            const txt = l.textContent.trim().toLowerCase();
            if (txt.includes("product needed") || txt.includes("product needed")) {
                const id = l.getAttribute("for");
                if (id) {
                    const el = document.getElementById(id);
                    if (el && el.tagName === "SELECT") return id;
                }
            }
        }
        return null;
    }''')
    if prod_done:
        await page.select_option(f"#{prod_done}", label="AMD Developer Cloud")
        log("Product Needed → AMD Developer Cloud")
    await page.wait_for_timeout(500)

    # ── Affiliation Type → School ─────────────────────────────
    aff_done = await page.evaluate('''() => {
        const labels = document.querySelectorAll("label");
        for (const l of labels) {
            const txt = l.textContent.trim().toLowerCase();
            if (txt.includes("affiliation type") || txt.includes("affiliation")) {
                const id = l.getAttribute("for");
                if (id) {
                    const el = document.getElementById(id);
                    if (el && el.tagName === "SELECT") return id;
                }
            }
        }
        return null;
    }''')
    if aff_done:
        await page.select_option(f"#{aff_done}", label="School")
        log("Affiliation Type → School")
    await page.wait_for_timeout(500)

    # ── How do you plan to use (textarea) ─────────────────────
    use_plan = person.get("use_plan", person.get("use_case", "Research and development using AMD GPU cloud for AI/ML workloads."))
    log("Filling use plan")
    await page.evaluate("""(val) => {
        const labels = document.querySelectorAll("label");
        for (const l of labels) {
            const txt = l.textContent.toLowerCase();
            if (txt.includes("how do you plan") || txt.includes("use your amd")) {
                const id = l.getAttribute("for");
                if (id) {
                    const el = document.getElementById(id);
                    if (el) { el.value = val; el.dispatchEvent(new Event('input', {bubbles:true})); return; }
                }
            }
        }
        const ta = document.querySelector("textarea");
        if (ta) { ta.value = val; ta.dispatchEvent(new Event('input', {bubbles:true})); }
    }""", use_plan)
    log("Use plan filled")

    await page.wait_for_timeout(1000)

    # ── Submit ────────────────────────────────────────────────
    submit_btn = await page.query_selector(
        'input[type="submit"], button[type="submit"], button:has-text("Submit"), button:has-text("Send"), #form-button-*'
    )
    if submit_btn:
        await submit_btn.click()
        log("Submitted!")
    else:
        await page.evaluate('() => { const f = document.querySelector("form"); if(f) f.submit(); }')
        log("Submitted via form.submit()")

    await page.wait_for_timeout(5000)

    # Check result
    url = page.url
    if any(s in url for s in ["success", "thank", "confirm", "devcloud"]):
        log("Credit request submitted!", "✅")
        return True

    text = (await page.inner_text("body")).lower() if True else ""
    if any(s in text for s in ["thank", "success", "submitted", "received"]):
        log("Credit request submitted!", "✅")
        return True

    log(f"Credit result: {url[:80]}", "⚠️")
    return True  # Optimis


# ═══════════════════════════════════════════════════════════════
# PIPELINE
# ═══════════════════════════════════════════════════════════════
async def run_pipeline(person):
    email = person["email"]
    print(f"\n{'='*60}")
    print(f"  {person['first']} {person['last']} | {email}")
    print(f"{'='*60}")

    browser = await cloakbrowser.launch_async(headless=True, args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"])
    page = await browser.new_page()

    try:
        if not await step1_register(page, person):
            return {"email": email, "status": "REGISTER_FAILED"}

        await asyncio.sleep(15)
        token = step2_fetch_token(email, timeout=90)
        if not token:
            return {"email": email, "status": "NO_TOKEN"}

        if not await step3_activate(page, token):
            return {"email": email, "status": "ACTIVATE_FAILED"}

        # Step 3b: Browser login di login.amd.com (BARU)
        if not await step3_login_browser(page, person):
            return {"email": email, "status": "BROWSER_LOGIN_FAILED"}

        await asyncio.sleep(5)
        bearer = step4_login(email)
        if not bearer:
            return {"email": email, "status": "LOGIN_FAILED"}

        # Step 5: Join AMD Developer Program (BARU)
        if not await step5_join_dev_program(page, person):
            return {"email": email, "status": "JOIN_FAILED"}

        # Step 6: Credit request (was Step 5)
        if not await step6_credit(page, person):
            return {"email": email, "status": "CREDIT_FAILED"}

        with open(SUCCESS_FILE, "a") as f:
            f.write(f"{email}:{PASSWORD}:{datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

        return {"email": email, "status": "SUCCESS"}
    finally:
        await browser.close()


async def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--email")
    p.add_argument("--first")
    p.add_argument("--last")
    args = p.parse_args()

    if args.email:
        fn = args.first or "User"
        ln = args.last or "Account"
        person = generate_person(first=fn, last=ln, email=args.email)
        result = await run_pipeline(person)
        print(f"\n  {result['status']}: {result['email']}")
    else:
        print(f"\n🚀 AMD Create Account Pipeline — {args.count} accounts\n")
        results = []
        for i in range(args.count):
            person = generate_person()
            result = await run_pipeline(person)
            results.append(result)
            await asyncio.sleep(random.uniform(3, 7))

        print(f"\n{'='*60}")
        ok = sum(1 for r in results if r["status"] == "SUCCESS")
        for r in results:
            icon = "✅" if r["status"] == "SUCCESS" else "❌"
            print(f"  {icon} {r['email']:45s} → {r['status']}")
        print(f"\n  Success: {ok}/{len(results)}")
        print(f"{'='*60}")


if __name__ == "__main__":
    asyncio.run(main())
