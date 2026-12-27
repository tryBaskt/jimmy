variable "name" {
  description = "Short name, such as api. Must be in the platform stack's `services` list, unless `repository` is set."
  type        = string
}

variable "repository" {
  description = "The service whose image it runs, if not its own"
  type        = string
  default     = null
}

variable "command" {
  description = "What the image runs, if not its usual command"
  type        = list(string)
  default     = null
}

variable "environment" {
  type = string
}

variable "release" {
  description = "Image tag to run"
  type        = string
}

variable "platform" {
  description = "The platform stack's outputs"
  type        = any
}

variable "cpu" {
  description = "1024 is one vCPU"
  type        = number
  default     = 256
}

variable "memory" {
  description = "In MB"
  type        = number
  default     = 512
}

variable "extra_environment" {
  type    = map(string)
  default = {}
}

variable "extra_policy_json" {
  description = "More permissions for the service's own code. The boundary in infra/bootstrap must allow them too."
  type        = string
  default     = null
}
