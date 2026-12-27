# Running ShopMate on AWS (step 6.5)

One small Linux server on AWS runs the app. Caddy sits in front of it for HTTPS.

```
Visitor's browser --https--> Caddy (:443) --> app container (:7860, React + FastAPI)
                                                  |-> Supabase prod (eu-central-1)
                                                  '-> GPT-OSS 120B via Groq, Gemini Flash-Lite fallback
```

| Piece | Choice | Why |
|---|---|---|
| Server | EC2 `t3.small` (2 vCPU, 2 GB RAM), Ubuntu 24.04, 20 GB disk, **eu-central-1 (Frankfurt)** | Enough memory for PyTorch + the embedding model. Same Region as the prod database (one chat answer makes 10-20 queries) and close to visitors in Jordan, the Gulf and Europe |
| App | The repo's `Dockerfile`, built on the server | The same image CI builds and smoke-tests |
| HTTPS | Caddy + Let's Encrypt, automatic | Free certificate, renewed by itself |
| Name | A free DuckDNS subdomain | HTTPS needs a domain name, not a bare IP address |
| Secrets | `/etc/shopmate/app.env`, readable by root only | Never in git, never in the image |
| Cost | About $23/month, paid by the Free plan's credits | Frankfurt prices: `t3.small` about $17.50, public IPv4 about $3.65, disk about $1.90 |

**The Free plan ends 6 months after the account was created** (or when the credits run
out). Check the account deadline and remaining credits before scheduling a migration.

---

## 1. AWS account (once)

1. Open the [sign-up page](https://signin.aws.amazon.com/signup?request_type=register) and use
   **Sign up for AWS (advanced)**, not "Sign up for AWS (new)". The "new" path makes "projects"
   owned by an AWS Builder ID, in a Region AWS picks from your contact details (you can't choose
   it), without a root user. This runbook needs a normal account where you pick the Region.
   When asked, choose the **Free plan**. Never click "Upgrade to paid plan": on the Free plan AWS
   can't charge you.
2. Turn on **MFA** (two-factor login) for the root user: account menu (top right) ->
   **Security credentials** -> **Assign MFA device** -> authenticator app.
3. In the top right, choose the Region **Europe (Frankfurt) eu-central-1**, and make it the
   default: gear icon -> **User settings** -> default Region.
4. **Earn the activity credits.** The $100 you start with lasts about 4 months at $23/month,
   and the Free plan ends when the credits run out. AWS adds $20 per activity: create a cost
   budget (**Budgets -> Create budget -> Monthly cost budget**), launch an EC2 instance (step 2
   does that), and create a Lambda function. Those three make $160, enough for the 6 months.

## 2. The server (once)

**EC2 -> Instances -> Launch instance:**

| Setting | Value |
|---|---|
| Name | `shopmate` |
| Image (AMI) | **Ubuntu Server 24.04 LTS**, 64-bit (x86). The Ubuntu tile may default to a newer release: pick 24.04 in the dropdown (`setup_server.sh` uses 24.04's package names). Changing the image resets the disk and firewall settings, so set those after it |
| Instance type | **t3.small** |
| Key pair | **Create new key pair**: name `shopmate-aws`, type ED25519, format `.pem`. AWS gives the file only once |
| Network settings | **Edit**, create a security group named `shopmate-web` with 3 rules: **SSH** with source type **Custom** = your home IPv4 address + `/32`; **HTTP** from Anywhere; **HTTPS** from Anywhere. Don't trust "My IP": if your browser reached AWS over IPv6 it fills in an IPv6 address (with colons), but the server only has IPv4, so SSH would time out. Your IPv4 address: `curl.exe -4 https://checkip.amazonaws.com` |
| Storage | **20 GiB gp3, encrypted**: Configure storage -> **Advanced** -> Volume 1 -> Encrypted: **Encrypted**, KMS key: the default `aws/ebs`. Free, and the disk will hold the secrets file. It can only be chosen at launch |

Then **Launch instance**.

**A fixed address:** EC2 -> **Elastic IPs** -> **Allocate Elastic IP address** -> Allocate.
Then tick the address's checkbox (the Actions menu stays grey until a row is ticked) ->
**Actions -> Associate Elastic IP address** -> choose the `shopmate` instance -> Associate.
Note the address (e.g. `192.0.2.10`). It replaces the instance's automatic public address, so
you pay for one IPv4 address, not two.

**The key file** goes from Downloads into `.ssh`, readable only by you (Windows' SSH refuses a
key others could read). In PowerShell:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.ssh"
Move-Item "$env:USERPROFILE\Downloads\shopmate-aws.pem" "$env:USERPROFILE\.ssh\shopmate-aws.pem"
icacls "$env:USERPROFILE\.ssh\shopmate-aws.pem" /inheritance:r /grant:r "$($env:USERNAME):(R)"
```

## 3. The name (once)

At [duckdns.org](https://www.duckdns.org/) sign in (with GitHub or Google), add a
subdomain, e.g. `shopmate-ai`, and set its **current ip** to the Elastic IP. The site will
be `https://shopmate-ai.duckdns.org`.

## 4. Set up the server (once)

Log in from PowerShell (`ubuntu` is the Ubuntu image's user):

```powershell
ssh -i "$env:USERPROFILE\.ssh\shopmate-aws.pem" ubuntu@<ELASTIC_IP>
```

Then, **on the server**:

```bash
# 1. A read-only "deploy key" so the server can download the (private) repository.
ssh-keygen -t ed25519 -N "" -f ~/.ssh/github_deploy -C "shopmate-aws-deploy"
cat ~/.ssh/github_deploy.pub
```

Copy the printed line. On GitHub: repository -> **Settings -> Deploy keys -> Add deploy key**,
title `aws-server`, paste it, and leave **Allow write access unticked** (read-only).

```bash
# 2. Use that key for github.com, then download the code.
printf 'Host github.com\n  IdentityFile ~/.ssh/github_deploy\n  IdentitiesOnly yes\n' >> ~/.ssh/config
chmod 600 ~/.ssh/config   # SSH ignores a config file that others could change
git clone git@github.com:Khaleel-K4/shopmate-assistant.git shopmate-react
cd shopmate-react
```

The first connection asks whether to trust github.com: compare the fingerprint with
[GitHub's published fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints),
then answer `yes`.

```bash
# 3. Docker, swap, the empty secrets file, automatic security updates.
sudo bash deploy/aws/setup_server.sh

# 4. The secrets: paste the template's lines with the real values from your .env.prod.
#    (nano: Ctrl+O, Enter to save; Ctrl+X to exit)
sudo nano /etc/shopmate/app.env

# 5. Check it without showing a secret: each name, its length and a short SHA-256
#    fingerprint of its value. Compare them with the same values in .env.prod.
sudo bash -c 'while IFS= read -r line; do case "$line" in [A-Z]*=*) k=${line%%=*}; v=${line#*=}; echo "$k len=${#v} fp=$(printf %s "$v" | sha256sum | cut -c1-12)";; esac; done < /etc/shopmate/app.env'

# 6. Build and start (the first build takes about 10 minutes; keep the SSH session open,
#    and if it drops, log in again and re-run: Docker reuses what was already built).
bash deploy/aws/update.sh
```

Use `deploy/aws/app.env.example` and set `APP_DOMAIN` to your own hostname from step 3.
Set `GROQ_API_KEY` on the server for GPT-OSS. Keep `GEMINI_API_KEY` for fallback.
Replace the example signing key with a newly generated secret. Copy the matching lines from `.env.prod` (its values
have no quotes, which Docker's format needs). Never screenshot the nano screen or `.env.prod`:
cutting a screenshot in half still shows half of each secret.

## 5. Deploying a new version

The AWS Compose service sets `SHOPMATE_INVOICE_MODE=samples` for both processes.
Keep this setting on the shared site. No change to the server's secrets file is needed.
After deployment, sign in as staff and check that Supplier invoices shows three
sample actions and no file picker. Local processes default to unrestricted PDF uploads.

Commit and push from the laptop, wait for CI to be green, then on the server:

```bash
cd ~/shopmate-react && bash deploy/aws/update.sh
```

### Deploying from a Git bundle

The hosted React release was transferred as a Git bundle, keeping the old checkout
available for rollback. For a bundle-based checkout, transfer the next verified
bundle over SSH, fetch its main branch and fast-forward to the reviewed commit
instead of pulling from GitHub. Use the release directory's Compose file with
`--env-file /etc/shopmate/app.env`. Preserve the previous image before rebuilding,
recreate Caddy if its mounted configuration changed and run
`python3 scripts/check_demo.py` from the project root after startup.

## 6. Day-to-day

All of these run on the server, in `~/shopmate-react/deploy/aws`:

| What | Command |
|---|---|
| Is it running? | `sudo docker compose --env-file /etc/shopmate/app.env ps` |
| App logs (last 100 lines, then follow) | `sudo docker compose --env-file /etc/shopmate/app.env logs -f --tail 100 app` |
| HTTPS / certificate logs | `sudo docker compose --env-file /etc/shopmate/app.env logs --tail 100 caddy` |
| Memory and CPU per container | `sudo docker stats --no-stream` |
| Restart the app | `sudo docker compose --env-file /etc/shopmate/app.env restart app` |
| Visitor-IP check (step 6.5) | `sudo docker compose --env-file /etc/shopmate/app.env logs app \| grep "visitor-ip check"` |

## 7. Security, in short

- **Firewall (security group):** SSH only from your own IPv4 address; 80/443 from anywhere;
  nothing else. Home internet often gets a new address when the router restarts: if SSH times
  out, check `curl.exe -4 https://checkip.amazonaws.com` and update the SSH rule
  (EC2 -> Security Groups -> `shopmate-web` -> Edit inbound rules).
- **Disk:** encrypted at rest (EBS encryption with AWS's default key, chosen at launch).
- **The app's port 7860 is never published**: only Caddy reaches it, on Docker's private network.
- **Secrets:** only in `/etc/shopmate/app.env` (mode 600, root). The image never contains them
  (CI checks that with planted fake secrets).
- **Deploy key:** read-only and only for this repository. Delete it on GitHub when the server goes.
- **Updates:** Ubuntu installs security updates by itself; `update.sh` rebuilds the app on the
  pinned base images.
- **Root account** protected with MFA.

## 8. Shutting it down

EC2 -> Instances -> select `shopmate` -> **Instance state -> Terminate**. Then **Elastic IPs ->
Release** the address (an address kept without a server still costs money on a paid plan),
and delete the deploy key on GitHub.
