# AWS OIDC setup for GitHub Actions deploys (no long-lived keys)

**Status: done.** The role `jp-extraction-github-deploy` exists, the repository variable `AWS_DEPLOY_ROLE_ARN` is set, and the first OIDC deploy
passed every step, including the health check, on 2026-11-29 ([run 46228492791](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46228492791)).
Every successful CI run on `main` now deploys automatically. The steps below are kept as the record of how it was set up and for rebuilding it.

Goal: the workflow `.github/workflows/deploy.yml` updates the Lambda function code **without any stored AWS access key**.
GitHub gives each workflow run a short-lived signed token; AWS checks it and lets the run assume one narrow IAM role for about an hour.

| Item | Value |
|---|---|
| AWS account | `531384333902` |
| Region | `ap-south-1` (Mumbai) |
| Lambda function | `jp-meeting-extraction-service` |
| GitHub repo | `Retro099/jp-meeting-extraction-service` |
| Only allowed branch | `main` |
| IAM role | `jp-extraction-github-deploy` (created 2026-11-29) |

Do this once, signed in as an account admin (root or an admin IAM user in the console). The `kage-deploy` user has a Mumbai-only policy and
cannot create IAM roles or OIDC providers, so do not use it for these steps. IAM itself is global, so the console region does not matter here.

## 1. Create the GitHub OIDC identity provider (once per account)

Console: IAM > Identity providers > Add provider > **OpenID Connect**
- Provider URL: `https://token.actions.githubusercontent.com`
- Audience: `sts.amazonaws.com`
- Click "Get thumbprint", then Add provider. (AWS now validates GitHub's certificate itself; the thumbprint is only a form requirement.)

CLI (CloudShell):
```bash
aws iam create-open-id-connect-provider \
  --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com
```
If it says the provider already exists, that is fine; skip this step.

## 2. Create the role with a trust policy locked to this repo and `main`

Save as `trust-policy.json`:
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::531384333902:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": [
            "repo:Retro099@106903163/jp-meeting-extraction-service@1445365509:ref:refs/heads/main",
            "repo:Retro099/jp-meeting-extraction-service:ref:refs/heads/main"
          ]
        }
      }
    }
  ]
}
```
```bash
aws iam create-role \
  --role-name jp-extraction-github-deploy \
  --assume-role-policy-document file://trust-policy.json \
  --max-session-duration 3600
```
The `sub` condition is exact (`StringEquals`, no wildcard), so a pull request, another branch, a fork or another repo cannot assume the role.

**Why two subjects.** GitHub's OIDC token for this repo carries an *immutable* subject that includes the owner and repository IDs:
`repo:Retro099@106903163/jp-meeting-extraction-service@1445365509:ref:refs/heads/main` (owner id `106903163`, repo id `1445365509`).
GitHub uses this format by default for repositories created after 2026-07-15
([GitHub changelog](https://github.blog/changelog/2026-04-23-immutable-subject-claims-for-github-actions-oidc-tokens/)).
The first deploy on 2026-11-29 failed with `Not authorized to perform sts:AssumeRoleWithWebIdentity` because the trust policy listed only
the plain-name form. The policy now lists both forms; each is pinned to this one repo and `refs/heads/main`.

The ID form is the one that matters: the IDs are never reused, so a trust policy on the ID form stays tied to this repository even if a
name is renamed or recycled. The plain-name entry is kept only as a fallback. **Hardening option (not done yet):** remove the plain-name
entry so only the ID form is trusted, which closes the name-reuse gap the immutable format was introduced for.
To see the exact subject a workflow sends, read the error in the "Configure AWS credentials" step of a failed run.

## 3. Give the role only what the deploy needs

Save as `deploy-policy.json`:
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "UpdateOneFunction",
      "Effect": "Allow",
      "Action": [
        "lambda:UpdateFunctionCode",
        "lambda:GetFunction",
        "lambda:GetFunctionConfiguration"
      ],
      "Resource": "arn:aws:lambda:ap-south-1:531384333902:function:jp-meeting-extraction-service"
    }
  ]
}
```
```bash
aws iam put-role-policy \
  --role-name jp-extraction-github-deploy \
  --policy-name jp-extraction-deploy-code-only \
  --policy-document file://deploy-policy.json
```
This is enough because the workflow only replaces the code ZIP. The role cannot change environment variables, cannot pass or edit IAM roles, and cannot touch
other functions or regions. `lambda:GetFunctionConfiguration` is used by `aws lambda wait function-updated`.
Honest caveat: Lambda's read APIs (`GetFunction`, `GetFunctionConfiguration`) return the function's environment variables, so this role *can read* them, only from `main`
and only inside a workflow run. `deploy.yml` never prints them (the update step filters its output with `--query`). It cannot change or exfiltrate them any other way.

## 4. Tell GitHub the role ARN

Repo > Settings > Secrets and variables > Actions > **Variables** tab > New repository variable
- Name: `AWS_DEPLOY_ROLE_ARN`
- Value: `arn:aws:iam::531384333902:role/jp-extraction-github-deploy`

(A role ARN is an identifier, not a secret, so a variable is fine.)

## 5. Test it (done 2026-11-29)

Actions tab > "Deploy to AWS Lambda" > Run workflow > branch `main`. Expected: build ZIP, "Configure AWS credentials" succeeds, the function code updates, the health check prints HTTP 200.
It now runs by itself after every successful CI run on `main`. (If the variable were ever removed, the automatic run would print a warning and deploy nothing.)
First successful run: [46228492791](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46228492791), 2026-11-29.

Common errors:
- `Not authorized to perform sts:AssumeRoleWithWebIdentity` **with the repo name spelled correctly**: GitHub is sending the immutable
  subject with IDs (`repo:Retro099@106903163/jp-meeting-extraction-service@1445365509:ref:refs/heads/main`), but the trust policy only
  lists the plain name. Add the ID form to the `sub` list as in step 2. This is exactly what happened on the first deploy (2026-11-29).
- `Not authorized to perform sts:AssumeRoleWithWebIdentity` in general: the `sub` in the trust policy does not match exactly (check repo name spelling and `ref:refs/heads/main`), the `aud` is not `sts.amazonaws.com`, or the provider was not created.
- `AccessDenied` on `UpdateFunctionCode`: the Resource ARN in step 3 has a typo or the wrong region/function name.
- `Could not load credentials`: the workflow lacks `permissions: id-token: write` (already set in `deploy.yml`).

## 6. Remove the old long-lived key (the whole point)

Once one OIDC deploy has worked: IAM > Users > `kage-deploy` > Security credentials > make the access key **Inactive**, then delete it after a day or two if nothing breaks.
Keep the user's console/MFA decision separate; the requirement here is that no AWS access key sits on any PC or in GitHub.

## Notes
- The live eval workflow (`live-eval.yml`) does **not** use AWS. It only needs the GitHub secret `AICREDITS_API_KEY`.
- The model API key for the running Lambda stays where it is now (encrypted Lambda environment variables). The deploy role cannot change it (see the caveat in step 3).
- The ZIP is about 5.4 MiB, well under Lambda's 50 MB direct-upload limit.
