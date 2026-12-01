"""
Dispatcher Lambda: consumes the sync queue (SQS) and starts one Fargate worker task per sync.

Message body: {"sync_id": "...", "user_id": "..."}. A failed start raises, so SQS retries and eventually moves the
message to the dead-letter queue.
"""

import json
import os

import boto3

ecs = boto3.client("ecs")


def handler(event, _context):
    for record in event.get("Records", []):
        message = json.loads(record["body"])
        response = ecs.run_task(
            cluster=os.environ["CLUSTER_ARN"],
            taskDefinition=os.environ["TASK_DEFINITION"],
            launchType="FARGATE",
            count=1,
            networkConfiguration={
                "awsvpcConfiguration": {
                    "subnets": os.environ["SUBNET_IDS"].split(","),
                    "securityGroups": [os.environ["SECURITY_GROUP_ID"]],
                    "assignPublicIp": "ENABLED",
                }
            },
            overrides={
                "containerOverrides": [
                    {
                        "name": os.environ["CONTAINER_NAME"],
                        "environment": [
                            {"name": "SYNC_ID", "value": message["sync_id"]},
                            {"name": "USER_ID", "value": message["user_id"]},
                        ],
                    }
                ]
            },
            startedBy=f"sync-{message['sync_id']}"[:36],
        )
        if response.get("failures"):
            raise RuntimeError(f"Could not start worker: {response['failures']}")
    return {"started": len(event.get("Records", []))}
