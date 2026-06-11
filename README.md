# AMD Create Account — Auto Registration Pipeline

Auto register akun AMD Developer Cloud via `create-account.html`.

## Flow

```
Step 1:  Register (create-account.html)        → browser
Step 2:  Activation Token (IMAP)               → sync
Step 3a: Activate (token + password)           → browser
Step 3b: Login di login.amd.com                → browser
Step 4:  HTTP Okta login                       → TETEP
Step 5:  Join Developer Program                → browser
Step 6:  Cloud Credit request (new form)       → browser
```

## Cara Pakai

### 1. Isi data akun di `accounts.txt`

Format: `first|last|linkedin|university|address1|address2|city|province|zip|phone|use_plan`

Kalo set `"name_split": true` di config.json, pake format: `full_name|linkedin|university|address1|address2|city|province|zip|phone|use_plan` (10 fields — `full_name` auto-split jadi first/last)

```
Keisha Dira Khansa|https://linkedin.com/in/keisha|...   → first=Keisha, last=Dira Khansa
```

```
Bagus|Tiko|https://linkedin.com/in/bagus-tiko|Universitas Indonesia|Jl. Sudirman 12|RT 03|Jakarta|DKI Jakarta|12940|08123456789|I want to use AMD GPUs for AI research
```

Tiap baris = 1 akun. Email otomatis: `bagustiko@sugabdmy.app`

### 2. Setup config

```bash
cp config.example.json config.json
# edit config.json: password, IMAP, email_domain
```

### 3. Jalankan

```bash
python amdregister.py --count 5
# atau 1 akun spesifik:
python amdregister.py --email user@domain.com --first User --last Test
```

## Data Files

| File | Fungsi |
|---|---|
| `accounts.txt` | **Lo isi** — data per akun |
| `data/addresses.txt` | Reference alamat (random fallback) |
| `data/universities.txt` | Reference universitas (random fallback) |
| `data/linkedin_list.txt` | Reference LinkedIn (fallback) |

## Config

```json
{
  "password": "password untuk akun baru",
  "imap_host": "imap.gmail.com",
  "imap_user": "email@gmail.com",
  "imap_password": "app password",
  "email_domain": "sugabdmy.app"
}
```
