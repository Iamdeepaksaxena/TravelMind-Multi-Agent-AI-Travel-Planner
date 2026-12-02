# TravelMind: Multi-Agent AI Travel Planner
TravelMind is an end-to-end multi-agent AI platform that automates travel planning. Specialised agents (built with **LangGraph**) check flights and fares, hotels, weather and exchange rates in parallel, then a planner agent (an LLM served by **Groq**) writes a complete trip plan. You can keep chatting in the same thread to change the date, the budget or the length of the trip. The backend is **FastAPI** with **PostgreSQL** for saved trips, and the web UI is plain **HTML, CSS and JavaScript** with an interactive **3D globe** that draws your flight route. It is ready to deploy on **Vercel**.

## System Architecture

![System Architecture](assets/System_architecture.png)
## 🎥 Demo Video
<a href="assets/Video1.mp4">
    <img src="assets/HomePage.png" width="900">
</a>

## 📸 Screenshots
| Trip summary | Flights |
|---|---|
| <img src="assets/TripSummary.png" width="450"> | <img src="assets/FlightDetails.png" width="450"> |

| Hotels | Weather |
|---|---|
| <img src="assets/HotelDetails.png" width="450"> | <img src="assets/WeatherDetails.png" width="450"> |

## ✨ Features
- 🌍 **3D globe UI:** drag to spin it; when you plan a trip it flies to your route and animates a flight arc from origin to destination.
- 🤖 **Parallel multi-agent pipeline:** flights, hotels, weather and currency agents run at the same time, then one planner writes the final answer (streamed live).
- 💬 **Chat-style follow-ups:** after a plan, ask for another date, a cheaper stay or one more day in the same conversation; questions are answered from the saved plan.
- 🎫 **Boarding-pass flight cards** (outbound and return, with the other flights of the same day), hotel cards with **Map** and **Website** buttons, weather tiles and an exchange-rate card.
- 💬 **Private trip history:** every browser gets its own saved trips; nobody sees anyone else's.
- 🛡️ **Honest by design:** it refuses what it cannot do instead of inventing an answer (see below).
- 🧪 **Tested:** 368 offline unit tests, an API health-check script and a live evaluation script.

## 🛡️ Safeguards (no made-up answers)
| Situation | What TravelMind does |
|---|---|
| Date in the past, or an impossible date (31 Feb) | Refuses with a clear reason (HTTP 400) |
| Not a trip request, a fictional place (Atlantis, Narnia), same origin and destination | Refuses before using any API |
| You give only a **month** ("January 2027") | Never invents a day; plans for the month and links to month-wide fare search |
| Exact date that is today or tomorrow | Shows real live flights |
| Any later date or a month | Does **not** show today's flights as if they matched. Shows an **outbound and a return flight** (return = trip length later) with airline, flight number, departure time, stops, duration and fare, chosen for your date or, for a month, the cheapest outbound + return together (suggested date). No data for your date: the nearest day with a flight. No data at all: a note with real Google Flights / Skyscanner links |
| Weather for a future trip | Shows the **typical** weather of that month (average of past years, never a fake forecast) |
| Hotels | Shows only the name and address returned by the API; no invented prices or amenities |
| LLM or API temporarily down | Says the planner is unavailable (HTTP 503) instead of guessing |

## 🧠 How it works
1. **Understand and validate.** Rules plus one LLM call turn the message into a trip (origin, destination, dates or month, trip length, budget). Past dates, fictional places and non-trip messages are refused here, before any API is used.
2. **Four agents run in parallel** (LangGraph): `flight_agent`, `hotel_agent`, `weather_agent` and `currency_agent`. They call APIs directly; no LLM is involved in fetching data.
3. **`final_agent`** (LLM) writes the plan from the fetched data only, streamed to the browser token by token.
4. **PostgreSQL** keeps the LangGraph checkpoints and a per-browser trip history, which is what makes follow-up chat possible.

| Layer | Technology |
|---|---|
| Agents / orchestration | LangGraph |
| LLM | Groq (`openai/gpt-oss-120b`, falls back to `gpt-oss-20b` when rate-limited) |
| Backend | FastAPI, Uvicorn |
| Database | PostgreSQL (LangGraph checkpoints + trip history) |
| Live data | AviationStack (live flights, today and tomorrow), Travelpayouts (day-by-day fares), Geoapify (hotels, geocoding), WeatherAPI (current weather), Open-Meteo (typical monthly weather), open.er-api.com (currency) |
| Frontend | HTML, CSS, vanilla JavaScript, canvas 3D globe (no frameworks) |
| Hosting | Vercel (static UI + Python serverless function) |
| CI/CD (optional) | Jenkins + SonarQube (see below) |

## 📂 Project Structure

```text
TravelMind-Multi-Agent-AI-Travel-Planner/
│
├── agent/
│   ├── __init__.py
│   ├── agent.py              # LangGraph pipeline, LLM setup, saved trips, follow-up chat
│   └── validation.py         # request understanding, follow-up merging, refusal rules
│
├── api/
│   └── index.py              # Vercel serverless entrypoint
│
├── assets/                   # screenshots, diagrams and the demo video
│   ├── System_architecture.png
│   ├── Request_flow.png      # request flow diagram (not shown in the README)
│   ├── HomePage.png, TripSummary.png, FlightDetails.png, HotelDetails.png, WeatherDetails.png
│   ├── Jenkins.png, LangSmith.png, SonarQube.png
│   └── Video1.mp4
│
├── backend/
│   └── fastapi.py            # FastAPI app (API + serves public/ locally)
│
├── common/
│   ├── __init__.py
│   ├── custom_exceptions.py
│   └── logger.py
│
├── custom_jenkins/
│   └── Dockerfile            # Jenkins image (with Docker)
│
├── logs/
│
├── public/                   # Web UI: plain HTML, CSS and JavaScript
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   ├── globe.js              # the interactive 3D globe (canvas, no libraries)
│   ├── globe-data.js         # generated land mask for the globe
│   ├── parsers.js
│   └── favicon.svg
│
├── scripts/
│   ├── deploy_ec2.sh         # runs on the EC2 server (called by Jenkins)
│   ├── check_apis.py         # one-command health check of every external API
│   ├── evaluate.py           # live end-to-end evaluation (resumable, token-budgeted)
│   └── make_land_mask.py     # regenerates public/globe-data.js
│
├── tests/                    # pytest suite (offline, no API keys needed)
│
├── tools/
│   ├── __init__.py
│   ├── currency_tool.py
│   ├── fare_tool.py          # day-by-day fares (Travelpayouts)
│   ├── flight_tool.py        # live flights (AviationStack), airports, search links
│   ├── maps_tool.py
│   └── weather_tool.py
│
├── .env                      # your secrets (never commit this)
├── .gitignore
├── Dockerfile                # the app image (used by the EC2 deploy)
├── Jenkinsfile
├── LICENSE
├── pytest.ini
├── README.md
├── requirements.txt
├── requirements-dev.txt
├── setup.py
└── vercel.json
```

# 🛠️ Setup Instructions

### 1. Clone the Repository
```bash
git clone https://github.com/Iamdeepaksaxena/TravelMind-Multi-Agent-AI-Travel-Planner.git
cd TravelMind-Multi-Agent-AI-Travel-Planner
```

### 2. Create and Activate a Virtual Environment
#### On Windows
```bash
python -m venv venv
venv\Scripts\activate
```
#### On Linux / macOS
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Create a `.env` file in the project root and add your API keys:
```env
GROQ_API_KEY=...             # https://console.groq.com
DATABASE_URL=postgresql://user:password@host:5432/dbname   # PostgreSQL (saved trips)
WEATHER_API_KEY=...          # https://www.weatherapi.com
GEOAPIFY_API_KEY=...         # https://www.geoapify.com
AVIATIONSTACK_API_KEY=...    # https://aviationstack.com (live flights for today/tomorrow)
TRAVELPAYOUTS_TOKEN=...      # https://travelpayouts.com (free; day-by-day fares for future dates)
DEFAULT_ORIGIN_IATA=DEL      # optional, departure airport when none is given
GROQ_MODEL=openai/gpt-oss-120b            # optional (default shown)
GROQ_FALLBACK_MODEL=openai/gpt-oss-20b    # optional (used when the main model is rate-limited)
LANGSMITH_TRACING=false      # optional; set true only with a valid LangSmith key
```

### 5. Check That Every API Works
```bash
python scripts/check_apis.py
```

### 6. Run the Application
The FastAPI backend also serves the web UI, so there is **only one terminal to run** (no separate frontend):
```bash
uvicorn backend.fastapi:app --reload
```
Open http://localhost:8000

### 7. Run the Tests (optional)
```bash
pip install -r requirements-dev.txt
python -m pytest
```

> Free-tier limits to know about: Groq allows about 200,000 tokens per model per day (one plan uses roughly 2,500), and AviationStack's free plan only returns live flights from today until tomorrow.

## 🔌 API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/travel` | Plan a trip; returns the finished plan as JSON. Body: `{"message": "..."}` |
| `POST` | `/api/travel/stream` | Same, streamed as newline-delimited JSON events (`intent`, `route`, `node`, `token`, `final`, `error`). Body: `{"message": "...", "thread_id": "..."}`; send the `thread_id` of an earlier plan to continue that chat |
| `GET` | `/api/threads` | The current browser's saved trips |
| `GET` | `/api/threads/{id}` | One saved trip (only if it belongs to this browser) |
| `GET` | `/api/health` | Health check |

The browser sends an anonymous `X-Client-Id` header (generated once and kept in `localStorage`) so each browser only sees its own trips. Errors always look like `{"success": false, "error": "..."}`: `400` means the request can't be planned (the message says why), `503` means the planner is temporarily unavailable.

## 🧪 Testing and evaluation
- `python -m pytest` runs 368 offline unit tests (date rules, request validation, follow-ups, routing, fares, weather, currency, hotels) in a couple of seconds.
- `python scripts/check_apis.py` calls every external service once and reports which ones work.
- `python scripts/evaluate.py` runs 98 real queries (78 trip requests in many phrasings and 20 requests that must be refused) through the live system and writes `eval_results.json`. It counts LLM tokens and **stops before Groq's daily limit**; run it again later and it resumes where it stopped.

Last full run on the author's own test set: **77 of 78 trip requests produced a complete plan (98.7%)** and **19 of 20 invalid requests were correctly refused (95%)**. The two misses were bugs found by this run and fixed afterwards. "Complete" means no error and all six plan sections present; it does not grade the quality of the writing.

## ☁️ Deploy to Vercel

The UI in `public/` is served as static files and the FastAPI app runs as a serverless
function (`api/index.py`), so one Vercel project hosts everything.

1. Push the repository to GitHub and **Import** it in Vercel (framework preset: *Other*; leave build command and output directory empty).
2. Add these **Environment Variables** (Project -> Settings -> Environment Variables):

   | Name | Required |
   |---|---|
   | `GROQ_API_KEY` | yes |
   | `DATABASE_URL` | yes (use a database that stays online, such as Neon or Supabase) |
   | `WEATHER_API_KEY` | yes |
   | `GEOAPIFY_API_KEY` | yes |
   | `AVIATIONSTACK_API_KEY` | yes |
   | `TRAVELPAYOUTS_TOKEN` | recommended (day-by-day fares for future dates) |
   | `DEFAULT_ORIGIN_IATA`, `GROQ_MODEL`, `GROQ_FALLBACK_MODEL` | optional |
   | `LANGSMITH_TRACING=false` | recommended |

3. Deploy, then open `https://<your-app>.vercel.app/api/health` (it should return `{"status":"ok"...}`) and try a trip.

Notes:
- Render's free PostgreSQL expires after a short time; Neon or Supabase free databases do not.
- A plan takes about 20 to 30 seconds; the function is configured with `maxDuration: 60` in `vercel.json` (the Hobby plan maximum).
- If `/api/...` returns an error, open **Deployments -> Functions -> Logs** in Vercel. The usual causes are a missing environment variable or an unreachable `DATABASE_URL`.
- Anyone with your URL can use your API keys. Add rate limiting or authentication before sharing it widely.

## For CI/CD Pipeline and deployement Phase
## WSL Installation
## 🐧 Installing Ubuntu via WSL and Docker Engine Inside Ubuntu (on Windows)

### 🔧 Step 1: Enable WSL and Virtualization
Open **PowerShell as Administrator** and run:
```powershell
wsl --install
```
If WSL is already installed, update it:
```powershell
wsl --update
```
> Reboot your system if prompted.
---

### 🛍️ Step 2: Install Ubuntu
1. Open **Microsoft Store**
2. Search for **Ubuntu**
3. Choose a version (e.g., **Ubuntu 22.04 LTS**)
4. Click **Get** or **Install**
5. Launch Ubuntu from Start Menu and set up username/password
---

### 🐳 Step 3: Install Docker Engine in Ubuntu (WSL)
Run the following commands in the Ubuntu terminal:
```bash
# 1. Update package index and install dependencies
sudo apt update
sudo apt install ca-certificates curl gnupg lsb-release -y

# 2. Add Docker’s official GPG key
sudo mkdir -p /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg

# 3. Set up the Docker repository
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
  https://download.docker.com/linux/ubuntu \
  $(lsb_release -cs) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

# 4. Install Docker Engine
sudo apt update
sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin -y

# 5. Add user to docker group (optional but recommended)
sudo usermod -aG docker $USER
```
> 🔁 **Restart the Ubuntu terminal** after running the above to apply group changes.
---
✅ You can now run Docker inside Ubuntu WSL:
```bash
docker --version
```

## ✅ Progress Checklist
The following essential setup steps have been completed:
- ✅ **WSL Setup Full**
  - Ubuntu installed via Microsoft Store
  - Docker Engine installed inside Ubuntu WSL
  - Project runs successfully in WSL

- ✅ **Dockerfile Created**
  - Dockerfile written for the project
  - Environment variables setup will be handled later
  - Do **not** include `.env` in the Dockerfile for now

- ✅ **GitHub Setup Completed**
  - Project is pushed to GitHub
  - `.gitignore` is properly configured and includes `.env`

---

🟢 **You are now ready to move forward with Deployment phase.**
Follow the steps below to deploy the application.
- Make sure you run commands inside a WSL terminal in VS Code
---
## 🛠️ Step 1 : Jenkins Setup for CI/CD (via Docker)
Follow the steps below to set up Jenkins inside a Docker container and configure it for the project:
### 1. Create `custom_jenkins` Folder ( already done if cloned )
### 2. Create Dockerfile Inside `custom_jenkins` ( already done if cloned )
### 3. Build Docker Image
Build the Docker image for Jenkins:
```bash
docker build -t jenkins-dind .
```
### 4. Run Jenkins Container
Run the Jenkins container with the following command:
```bash
docker run -d --name jenkins-dind \
  --privileged \
  -p 8080:8080 -p 50000:50000 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v jenkins_home:/var/jenkins_home \
  jenkins-dind
```
> After successful execution, you'll receive a long alphanumeric string.
### 5. Verify the Running Container
To verify if the Jenkins container is running:
```bash
docker ps
```
### 6. Get Jenkins Logs and Password
To retrieve Jenkins logs and get the initial admin password:
```bash
docker logs jenkins-dind
```
You should see a password in the output. Copy that password.
### 7. Find WSL IP Address
Run the following command to get the IP address of your WSL environment:
```bash
ip addr show eth0 | grep inet
```
### 8. Access Jenkins
Now, access Jenkins on your browser using the following URL (replace `172.23.129.123` with the actual WSL IP address you retrieved):
```text
http://172.23.129.123:8080
```
### 9. Install Python and Set Up Jenkins
Return to the terminal and run the following commands to install Python inside the Jenkins container:
```bash
docker exec -u root -it jenkins-dind bash
apt update -y
apt install -y python3
python3 --version
ln -s /usr/bin/python3 /usr/bin/python
python --version
apt install -y python3-pip
exit
```

### 10. Restart Jenkins Container
Restart the Jenkins container to apply changes:
```bash
docker restart jenkins-dind
```
### 11. Sign in to Jenkins
Go to the Jenkins dashboard and sign in using the initial password you retrieved earlier.
---
## 🔗 Step 2 : GitHub Integration with Jenkins
Follow the steps below to integrate GitHub with Jenkins for automated pipeline execution:
### 1. Generate Personal GitHub Access Token
1. Go to **GitHub**.
2. Navigate to **Settings** -> **Developer Settings** -> **Personal Access Tokens** -> **Classic**.
3. Click on **Generate New Token**.
4. Provide a **name** and select the following **permissions**:
   - `repo` (for repository access)
   - `repo_hook` (for hook access)
5. Click **Generate Token**.
6. **Save** the token securely somewhere (you will not be able to view it again after this page).
---

### 2. Add GitHub Token to Jenkins
1. Go to the **Jenkins Dashboard**.
2. Click **Manage Jenkins** -> **Manage Credentials** -> **Global**.
3. Click **Add Credentials**.
4. In the **Username** field, enter your **GitHub account name**.
5. In the **Password** field, paste the **GitHub token** you just generated.
6. In the **ID** field, enter a name for this credential (e.g., `github-token`).
7. Add a **Description** (e.g., `GitHub access token`).
8. Click **OK** to save the credentials.
---

### 3. Create a Pipeline Job in Jenkins
1. Go to the **Jenkins Dashboard**.
2. Click on **New Item**.
3. Select **Pipeline** and provide a name for the job.
4. Click **Apply** and then **Create**.
---

### 4. Configure Pipeline Checkout
1. On the left sidebar of the Jenkins job, click **Pipeline Syntax**.
2. Under **Step**, select **checkout**.
3. Fill in the necessary details, such as:
   - **Repository URL** (your GitHub repository URL)
   - **Credentials** (select the `github-token` created earlier)
4. Click **Generate Pipeline Script**.
5. Copy the generated script.
---

### 5. Create `Jenkinsfile` in VS Code
1. Open **VS Code** and create a file named **`Jenkinsfile`** ( already done if cloned )
2. For now only keep the first stage of Jenkinsfile rest should be commendted out.
> **Explanation**: This simple pipeline has one stage, **Checkout**, where Jenkins will fetch the latest code from your GitHub repository.
3. Push the `Jenkinsfile` to your GitHub repository.
---

### 7. Run the Pipeline
1. Go back to the **Jenkins Dashboard**.
2. Click on **Build Now** for your pipeline job.
3. Wait for the build process to complete.
---

### 8. Check Pipeline Success
Once the pipeline finishes, you will see a success message, indicating that your first pipeline run was successful. Additionally, in the **Workspace** of the job, you will see that Jenkins has cloned your GitHub repository.
---


# 📊 Step 3 : SonarQube Integration with Jenkins
Follow these steps to integrate **SonarQube** with Jenkins for code quality analysis.
### 1. Download and Run SonarQube Docker Container
1. Go to **DockerHub** and search for **SonarQube**. Scroll down to find the commands.
2. Run the following commands in a new WSL terminal to configure the system:
```bash
sysctl -w vm.max_map_count=524288
sysctl -w fs.file-max=131072
ulimit -n 131072
ulimit -u 8192
```
3. Run the SonarQube container with the appropriate settings. Make sure to change the container name to `sonarqube-dind` and remove the dollar sign (`$`) from the command. You will find the command in the **Demo** section of DockerHub.
```bash
docker run -d --name sonarqube-dind \
  -p 9000:9000 \
  -e SONARQUBE_JDBC_URL=jdbc:postgresql://localhost/sonar \
  sonarqube
```
4. Check if the container is running:
```bash
docker ps
```
5. Access **SonarQube** on `http://<WSL_IP>:9000` (replace `<WSL_IP>` with your WSL IP address). Log in using the default credentials:
- **Username:** `admin`
- **Password:** `admin`
---

### 2. Install Jenkins Plugins for SonarQube
1. Go to **Jenkins Dashboard** -> **Manage Jenkins** -> **Manage Plugins**.
2. Install the following plugins:
   - **SonarScanner**
   - **SonarQualityGates**
3. Restart the Jenkins container inside wsl:
```bash
docker restart jenkins-dind
```
---
### 3. Set Up SonarQube in Jenkins
1. Go to **SonarQube** -> **Create a Local Project**.
   - Enter a name for the project (e.g., `TravelMind LLMOps`).
   - Set the **Main Branch**.
   - Save the project.
2. Go to **SonarQube** -> **My Account** (top-right) -> **Security** -> **Generate New Token**.
   - Provide a name (e.g., `global-analysis-token`) and generate the token.
   - Copy the generated token.
3. Go to **Jenkins Dashboard** -> **Manage Jenkins** -> **Credentials** -> **Global**.
4. Add a new **Secret Text** credential:
   - **ID:** `sonarqube-token`
   - **Secret:** Paste the token from SonarQube.
   - Click **OK** to save.
---

### 4. Configure SonarQube in Jenkins
1. Go to **Manage Jenkins** -> **System Configuration**.
2. Scroll down to **SonarQube Servers** and click **Add SonarQube**.
   - **Name:** `SonarQube` (or any name you prefer)
   - **URL:** `http://<WSL_IP>:9000` (replace `<WSL_IP>` with your actual IP address)
   - Select **SonarQube Token** from the credentials dropdown.
   - Apply and save.
3. Go to **Manage Jenkins** -> **Tools** and look for **SonarQube Scanner**.
   - Select **SonarQube Scanner** and configure it.
   - Tick the option **Install Automatically**.
---

### 5. Create a Stage in `Jenkinsfile` for SonarQube
1. Open the **Jenkinsfile** in **VS Code** and add the Sonarqube stage ( already provided in the code )
2. Push the changes to your **GitHub** repository.
---

### 6. Create a Docker Network for Jenkins and SonarQube
1. Run the following command to create a new Docker network:
```bash
docker network create dind-network
```
2. Connect both containers to the new network:
```bash
docker network connect dind-network jenkins-dind
docker network connect dind-network sonarqube-dind
```
3. Update the `Jenkinsfile` to use the container name instead of the IP address: (already done in code)
```groovy
-Dsonar.host.url=http://sonarqube-dind:9000
```
---
### 8. Final Pipeline Run
1. Trigger the **Jenkins Pipeline**.
2. The build should now be successful, and the code will be analyzed by **SonarQube**.

---
### 9. View Results in SonarQube
Go to **SonarQube** and see the code quality report generated for your project.
---


# 🚀 Step 4 : Tests and Deployment from Jenkins (Vercel and AWS EC2)
The `Jenkinsfile` has the stages **Clone → Run Tests → SonarQube → Deploy**. Out of the box it only clones, tests and scans, so it runs without any hosting account. Deploying is opt-in: after adding the credentials below, run the job with **Build with Parameters** and tick `DEPLOY_VERCEL`. The EC2 stage is commented out in the `Jenkinsfile` (remove the leading `//` in the `parameters` block and in the `AWS EC2` stage once the server exists). A failing test turns the *Run Tests* stage yellow (unstable) and the pipeline continues.

### 1. Run Tests stage
Nothing to set up. The tests are offline and run with `pytest` inside the Jenkins container (the Python you installed in Step 1, point 9). A failing test stops the pipeline before anything is deployed.

### 2. Deploy to Vercel
1. In **Vercel**: Project → Settings → Git → **Deploy Hooks**. Create a hook for the `main` branch and copy its URL.
2. In **Jenkins**: Manage Jenkins → Credentials → add two **Secret text** credentials:
   - `vercel-deploy-hook` = the hook URL
   - `vercel-app-url` = `https://<your-app>.vercel.app`
3. The stage calls the hook, then checks `/api/health` of the live site until it answers (up to 3 minutes).

> Vercel also deploys by itself on every push when the repo is imported from GitHub. To deploy only through Jenkins, set Vercel → Settings → Git → **Ignored Build Step** to `exit 0`.

### 3. Deploy to AWS EC2
The app runs as one Docker container (`Dockerfile`) on a small EC2 server. Jenkins connects over SSH and runs `scripts/deploy_ec2.sh`, which pulls the latest code, rebuilds the image, replaces the container and waits for `/api/health`.

**Create the server (AWS console, once):**
1. EC2 → **Launch instance**: Ubuntu Server **24.04 LTS**, a **Free tier eligible** type (`t3.micro` / `t2.micro`), a new **key pair** (`.pem`, keep it safe), and a **20 GiB** disk.
2. Security group inbound rules (both IPv4): **SSH, port 22** (source: **My IP**, or `0.0.0.0/0` if your IP changes often; login is key-only) and **HTTP, port 80** (`0.0.0.0/0`).
3. EC2 → **Elastic IPs** → Allocate → **Associate** it with the instance, so the address does not change after a restart.

**Prepare the server (SSH in, once):**
```bash
ssh -i travelmind-key.pem ubuntu@<elastic-ip>
sudo apt update && sudo apt install -y docker.io git curl
sudo usermod -aG docker ubuntu
# 1 GB of RAM: add swap so `docker build` does not run out of memory
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
exit
```
Copy your API keys to the server (from your computer) and lock the file. This is the only place the keys live on the server, they are never committed:
```bash
scp -i travelmind-key.pem .env ubuntu@<elastic-ip>:~/travelmind.env
ssh -i travelmind-key.pem ubuntu@<elastic-ip> "chmod 600 ~/travelmind.env"
```

**Connect Jenkins:**
1. Install the **SSH Agent** plugin.
2. Add two credentials: `ec2-ssh-key` (**SSH Username with private key**, username `ubuntu`, paste the whole `.pem`) and `ec2-host` (**Secret text**, `ubuntu@<elastic-ip>`).
3. Uncomment the EC2 parameter and stage in the `Jenkinsfile`, then run the job with **Build with Parameters** and tick `DEPLOY_EC2`.
4. Open `http://<elastic-ip>/api/health`. It should return `{"status":"ok"...}`.

**Trigger on every push:** a Jenkins running inside WSL cannot be reached by a GitHub webhook, so in the job set **Build Triggers → Poll SCM** to `H/5 * * * *`.

### 4. Clean up (avoid AWS charges)
When you are done with the demo: EC2 → **Terminate** the instance, then **Elastic IPs → Release** the address (an Elastic IP that is not attached to a running instance is billed). Put a small **Budget alert** in AWS Billing.
