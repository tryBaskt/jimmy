# dev2 bootstrap IAM

The GitHub deploy role (`jimmy-dev2-github-deploy`) and the permissions boundary for application roles
(`jimmy-dev2-workflow-permissions-boundary`) were created by hand, not by Terraform. The investor-profile
stacks need permissions they do not have yet. These files list exactly what to add; nothing here is applied
automatically by the deploy workflow.

| File | Applied as (2026-11-30) |
|---|---|
| `deploy-role-additions.json` | Managed policy `jimmy-dev2-investor-profile-deploy`, attached to the deploy role (the role's inline policies are at the 10 KB limit) |
| `boundary-additions.json` | Version v2 of the managed policy `jimmy-dev2-workflow-permissions-boundary` (v1 plus these statements) |

To change them later, create a new version of the managed policy (`aws iam create-policy-version ... --set-as-default`).

What they unlock:

- **Deploy role**: read RDS state (`rds:Describe*`), use the AWS-managed KMS keys through RDS and Secrets Manager,
  tag the dispatcher trigger and API Gateway resources, create the run queues (SQS), the Aurora cluster, instance and subnet group (plus the RDS-managed
  password secret and the RDS service-linked role, which this account does not have yet), the Anthropic and
  Bigdata.com secrets, the database security-group ingress rule, the dispatcher's SQS trigger, API route
  replacement, task-definition replacement, and the documents bucket lifecycle rule.
- **Boundary**: lets application roles send and consume run messages, call the RDS Data API, and read the API-key
  and database secrets.

Resource names follow the existing patterns (`jimmy-dev2-*-api`, `-worker`, `-execution`, `-runtime`,
`jimmy-dev2-*-runs-<account>`), so no existing statement needs to change.

The deploy role is deliberately **not** allowed to delete the database (`rds:DeleteDBCluster`). If Terraform ever
marks the cluster for replacement, fix it by hand (for example `terraform untaint aws_rds_cluster.main`) instead of
granting delete.

### Research feed (2026-12-01)
- Deploy role: create the `alias/jimmy-dev2-research-feed` KMS alias (the key itself is covered by the existing tagged-key
  statements) and manage the `jimmy-dev2-google-oauth-client` secret.
- Boundary: read the Google OAuth secret, and `kms:Encrypt`/`kms:Decrypt` on keys tagged `Component=research-feed` (Gmail
  refresh tokens).

Longer term these roles should move into a Terraform bootstrap stack.
