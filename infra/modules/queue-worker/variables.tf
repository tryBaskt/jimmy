variable "name" {
  description = "Short name for the queue and the Lambda, such as email-scans"
  type        = string
}

variable "environment" {
  type = string
}

variable "image" {
  type = string
}

variable "handler" {
  description = "The Python function to run, such as api.email_scans.worker.handler"
  type        = string
}

variable "platform" {
  description = "The platform stack's outputs"
  type        = any
}

variable "memory" {
  description = "In MB"
  type        = number
}

variable "at_once" {
  description = "How many messages are worked on at the same time"
  type        = number
}

variable "extra_environment" {
  type    = map(string)
  default = {}
}

variable "extra_policy_json" {
  description = "More permissions for the Lambda. The boundary in infra/bootstrap must allow them too."
  type        = string
}
