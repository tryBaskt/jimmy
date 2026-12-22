environment = "dev2"

# Cognito user pool jimmy-dev2-users, which was made before this Terraform and isn't managed by it
user_pool_id        = "us-east-1_jDkcLNyl9"
user_pool_client_id = "4l59sn2qrok6hpp52jnt0qu067"

vpc_cidr         = "10.20.0.0/16"
database_max_acu = 2
