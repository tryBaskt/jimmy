# infra

Terraform for Jimmy, deployed only by GitHub Actions. The branch is the environment: pushing to `dev2` deploys dev2.

| Folder | What it is |
|---|---|
| `envs/` | One settings file per environment |
| `stacks/platform` | What every service shares: network, Aurora, ECS cluster, image repositories, and the KMS key |
| `stacks/api` | The main backend service, the S3 buckets for research papers, portfolio statements, notes, and what the AI is asked and answers (`exchanges.tf`), the DynamoDB tables for portfolio profiles, what Jimmy knows about each user (`user_profiles.tf`), and prompts, the queues and Lambdas for watchlist and portfolio checks, email scans, portfolio profiles, search, and the daily review of what's new about each user, the Lambda that updates the tables and adds new prompts on each deploy (`migrations.tf`), and the schedules for email scans and the daily review. Also Jimmy, the agent, with its queue (`agent.tf`): an ECS service that runs the API's image. |
| `stacks/gateway` | API Gateway, the WebSocket API that tells open pages when something is new (`sockets.tf`), and the Lambda that starts services and passes requests on |
| `stacks/frontend` | CloudFront and the S3 buckets for the website and plug-in logos |
| `modules/ecs-service` | One ECS service. Every backend service uses it. |
| `modules/queue-worker` | An SQS queue, and the Lambda that works through it. It runs from the service's image, outside the network, and uses the database through Aurora's Data API. |
| `bootstrap/` | What GitHub Actions needs before its first deploy |

Services start at 0 tasks. The Lambda starts one on the first request, and it stops itself after 90 idle minutes.
The API starts the agent, when Jimmy's page opens or a question comes in.
The database pauses after 90 minutes without connections, and takes about 15 seconds to wake up.

## First deploy of an environment

Run once, by someone with admin access to AWS. It makes the Terraform state bucket and the role GitHub signs in as:

```bash
aws cloudformation deploy --stack-name jimmy-dev2-github-deploy --template-file infra/bootstrap/github-deploy.yml --parameter-overrides Environment=dev2 --capabilities CAPABILITY_NAMED_IAM --region us-east-1 --profile siby_baskt
```

Run the same command again after changing that file, before merging anything that needs the change. It also holds the limit on
what any service may be allowed to do, so a service that needs a new kind of AWS access needs it added there too.

The GitHub environment needs three secrets: `AWS_ACCOUNT_ID`, `GOOGLE_CLIENT_ID`, and `GOOGLE_CLIENT_SECRET` (dev2 has them). In the
Google Cloud console, that client must allow the redirect address `<website>/plug-ins`. Then merge to `dev2`.

## Add a service

1. Put the code in `services/<name>`, with a `Dockerfile`. Start the app with `create_app` from `jimmy_common.service`.
2. Add the name to `services` in `stacks/platform/main.tf`.
3. Copy `stacks/api` to `stacks/<name>`, and change the name in `main.tf` and `versions.tf`.
4. Add its paths to `routes` in `stacks/gateway/main.tf`. A new path in a service that already exists goes there too, or the website can't reach it.
5. Copy the `api` job in `.github/workflows/deploy.yml`, and add the new job to the gateway's `needs`.

## Add prod

1. Make a Cognito user pool for prod, and add `envs/prod.tfvars`.
2. Run the command above with `prod`, and make a `prod` GitHub environment that only the `prod` branch can use.
3. Add `prod` to the branches in `deploy.yml` and `ci.yml`, and protect the branch.

## Good to know

- Cognito isn't in Terraform. The dev2 user pool was made earlier, and its ids are in `envs/dev2.tfvars`.
- GitHub Actions can't delete the database. To replace it, turn off deletion protection and delete it by hand.
