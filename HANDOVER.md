# SwiftInvite Handover Guide

This guide takes you from the source code to your own running copy of SwiftInvite, using **your own** Google Cloud project and database. Follow it in order.

SwiftInvite is a web app for a committee. You upload a member list, pick departments, and it creates a Google Calendar event that invites everyone in them.

| Part | What It Does |
| --- | --- |
| Python app (FastAPI) | Serves the web pages and talks to Google Calendar |
| Google Cloud Run | Hosts the app on the internet |
| Google sign-in (OAuth) | Lets a user log in and send invites from their own calendar |
| PostgreSQL on Supabase | Stores members, meetings and sign-in tokens |

## What You Need

1. A Google account.
2. A payment card for Google Cloud billing. Cloud Run has a free allowance, but billing must be switched on. Set a budget alert in the Google Cloud console.
3. A free [Supabase](https://supabase.com) account.
4. [Python 3.11](https://www.python.org/downloads/). Newer versions can fail to install the pinned packages (3.15 does).
5. The [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) (`gcloud`).
6. A macOS or Linux terminal. On Windows, use WSL.

Get the code by forking this repository on GitHub and cloning your fork. Run every command from the project folder, in the same terminal window.

## Step 1: Run It on Your Computer

This uses **test mode**, which skips Google sign-in and stores data in a local file. Invites will not be sent in this mode.

```bash
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp env.local.example .env
python main.py
```

Open <http://localhost:8000>. Press `Ctrl+C` to stop.

## Step 2: Create Your Google Cloud Project

Choose a project ID that nobody else in the world is using. The region below is Mumbai.

```bash
export PROJECT_ID=your-project-id
export REGION=asia-south1

gcloud auth login
gcloud projects create "$PROJECT_ID"
gcloud config set project "$PROJECT_ID"
gcloud billing accounts list
```

Copy the billing account ID from the last command into this one.

```bash
gcloud billing projects link "$PROJECT_ID" --billing-account=YOUR_BILLING_ACCOUNT_ID
```

Then switch on the services and let Google build your app.

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com calendar-json.googleapis.com

export PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder

export APP_URL="https://swiftinvite-${PROJECT_NUMBER}.${REGION}.run.app"
echo "$APP_URL"
```

The last line prints **your app's address**. Keep it for the next steps.

## Step 3: Set Up Google Sign-In

In the [Google Cloud console](https://console.cloud.google.com/auth/overview), select your project and open **Google Auth Platform**.

1. Under **Branding**, enter the app name and your email.
2. Under **Audience**, choose **External** and leave the status as **Testing**.
3. Still under **Audience**, add every person who will sign in as a **test user**, including yourself (100 at most).
4. Under **Data Access**, add the scopes `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile` and `.../auth/calendar`.
5. Under **Clients**, create a client of type **Web application**.
6. Add the authorised redirect URI, which is your app's address followed by `/auth/callback`.
7. Copy the **Client ID** and **Client Secret**.

## Step 4: Create the Database

1. In Supabase, create a new project in a region close to your app (Mumbai for the region above).
2. For the database password, use the output of `openssl rand -hex 24`. It has no symbols that break the connection address.
3. Click **Connect** and copy the **Session pooler** connection string. It contains `pooler.supabase.com` and port `5432`.
4. Put your password into that string.
5. In the Supabase project settings, **turn off the Data API**. SwiftInvite does not use it, and it can expose your tables.

**Do not use the Direct connection string.** It needs IPv6, which Cloud Run does not use by default.

You do not need to create any tables. The app creates them when it first starts.

## Step 5: Put It Online

First, generate two secret keys.

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Create the file `~/swiftinvite-env.yaml` in your home folder, **outside the project**, so it is never committed or uploaded with the code.

```yaml
GOOGLE_CLIENT_ID: "your-client-id.apps.googleusercontent.com"
GOOGLE_CLIENT_SECRET: "your-client-secret"
REDIRECT_URI: "https://swiftinvite-PROJECT_NUMBER.REGION.run.app/auth/callback"
SESSION_SECRET_KEY: "output of the first command"
ENCRYPTION_KEY: "output of the second command"
DATABASE_URL: "your Session pooler connection string"
LOCAL_DEV_MODE: "False"
DEBUG: "False"
```

Keep a private copy of these values, for example in a password manager. Then deploy.

```bash
gcloud run deploy swiftinvite --source . --region "$REGION" \
  --allow-unauthenticated --max-instances 1 \
  --env-vars-file ~/swiftinvite-env.yaml
```

Answer `Y` if asked to create a repository. `--max-instances 1` limits how many database connections the app can open.

## Step 6: Check It Works

1. Run `curl "$APP_URL/health"`. It should show `"status":"healthy"`.
2. Open your app's address. **Use exactly the address in `REDIRECT_URI`**, because signing in from any other address fails.
3. Sign in with a test user. Google warns that the app is unverified, and you can continue.
4. Upload a CSV that contains **only your own email address**.
5. Create an invite and check that it appears in your Google Calendar.

The CSV needs these three columns. A department written as `Parent - Child` is grouped under its parent.

```csv
name,email,department
Your Name,you@example.com,Logistics
```

To add real members, copy `data/rosters/roster_template.csv` and follow `data/rosters/README.md`. The other CSV files there are made-up test data, so **do not send invites to them**.

## Optional: Deploy Automatically From GitHub

With this set up, **every push to `main` replaces the live app**. On a fork, first turn workflows on under the **Actions** tab. First edit `PROJECT_ID` and `REGION` in `.github/workflows/deploy.yml` to your values. Then, with the [GitHub CLI](https://cli.github.com) signed in, run the following.

```bash
gcloud iam service-accounts create github-deployer
export DEPLOYER="github-deployer@${PROJECT_ID}.iam.gserviceaccount.com"

for ROLE in roles/run.admin roles/run.sourceDeveloper roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:$DEPLOYER" --role="$ROLE"
done

gcloud iam service-accounts add-iam-policy-binding \
  "${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --member="serviceAccount:$DEPLOYER" --role=roles/iam.serviceAccountUser

gcloud iam service-accounts keys create ~/swiftinvite-deploy-key.json --iam-account="$DEPLOYER"
gh secret set GCP_SA_KEY < ~/swiftinvite-deploy-key.json
rm ~/swiftinvite-deploy-key.json
```

**Never save a key file inside the project folder.** Anyone holding it can act on your Google Cloud project.

## Day-to-Day Tasks

In a new terminal, set `REGION` and `APP_URL` again before using these.

| Task | How |
| --- | --- |
| Release a code change | `gcloud run deploy swiftinvite --source . --region "$REGION"` |
| Change one setting | `gcloud run services update swiftinvite --region "$REGION" --update-env-vars KEY=VALUE` |
| Read recent errors | `gcloud run services logs read swiftinvite --region "$REGION" --limit 50` |
| List earlier versions | `gcloud run revisions list --service swiftinvite --region "$REGION"` |
| Go back to a version | `gcloud run services update-traffic swiftinvite --region "$REGION" --to-revisions NAME=100` |
| Let a new person sign in | Add them as a test user (Step 3) |

Settings are kept between releases. **Avoid `--set-env-vars` when changing one setting**, because it removes all the others.

### Keep the Free Database Awake

Supabase pauses free projects after about a week without use. A daily scheduled request prevents this.

```bash
gcloud services enable cloudscheduler.googleapis.com
gcloud scheduler jobs create http swiftinvite-keep-alive --location="$REGION" \
  --schedule="0 9 * * *" --uri="$APP_URL/api/keep-alive" --http-method=POST
```

## Troubleshooting

| What You See | What to Do |
| --- | --- |
| `redirect_uri_mismatch` | Make the address in Google Auth Platform, `REDIRECT_URI` and your browser identical |
| "Access blocked" at sign-in | Add that Google account as a test user |
| Invites fail after you have been signed in for a while | Sign out and sign in again |
| Database connection errors | Check that the Supabase project is running and that you used the Session pooler string |
| `psycopg2-binary` fails to install | Use Python 3.11 |
| `table users already exists` | Skip `init_db.py` and `alembic upgrade`. The app has already created the tables |

## Known Problems

1. Every signed-in user can see and change the whole member list. There is no administrator role, so **your test-user list decides who has access**.
2. **Uploading a CSV replaces the entire list**, so include everyone each time.
3. The app does not ask Google for a long-lived sign-in token, so expect calendar actions to stop working about an hour after sign-in.
4. Meeting records older than 90 days are deleted when the app starts.
5. `POST /api/keep-alive` needs no sign-in so that the scheduled request can reach it. It only writes a timestamp.

6. A member name containing an apostrophe, such as O'Brien, is likely to break that row's Edit button, because the page puts names straight into its script.

If you add a new route to `main.py`, give it `current_user=Depends(auth.get_current_user)`. Without it, anyone on the internet can call the route.
