# dev2 bootstrap IAM

The GitHub deploy role (`jimmy-dev2-github-deploy`) and the permissions boundary for application roles
(`jimmy-dev2-workflow-permissions-boundary`) were created by hand, not by Terraform. The investor-profile
stacks need permissions they do not have yet. These files list exactly what to add; nothing here is applied
automatically.

| File | Add to |
|---|---|
| `deploy-role-additions.json` | The deploy role's inline policy `jimmy-dev2-github-deploy-permissions` (or a new inline policy on the role) |
| `boundary-additions.json` | A new version of the managed policy `jimmy-dev2-workflow-permissions-boundary` |

What they unlock:

- **Deploy role**: create the run queues (SQS), the Aurora cluster, instance and subnet group (plus the RDS-managed
  password secret and the RDS service-linked role, which this account does not have yet), the Anthropic and
  Bigdata.com secrets, the database security-group ingress rule, the dispatcher's SQS trigger, API route
  replacement, task-definition replacement, and the documents bucket lifecycle rule.
- **Boundary**: lets application roles send and consume run messages, call the RDS Data API, and read the API-key
  and database secrets.

Resource names follow the existing patterns (`jimmy-dev2-*-api`, `-worker`, `-execution`, `-runtime`,
`jimmy-dev2-*-runs-<account>`), so no existing statement needs to change.

Longer term these roles should move into a Terraform bootstrap stack.
