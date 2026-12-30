terraform {
  required_version = ">= 1.5.0, < 2.0.0"

  required_providers {
    porkbun = {
      source  = "jianyuan/porkbun"
      version = "= 0.5.0"
    }
  }
}

variable "record_id" {
  description = "Existing Porkbun numeric DNS record ID, obtained from the DNS console or API."
  type        = string
  default     = "615666546"
  validation {
    condition     = can(regex("^[0-9]+$", var.record_id))
    error_message = "record_id must be the existing numeric Porkbun DNS record ID."
  }
}

provider "porkbun" {}

variable "vps_ipv4" {
  description = "Public address for the Jellyfin proxy. Review any migration plan before applying."
  type        = string
  default     = "51.195.150.32"
  validation {
    condition     = can(cidrnetmask("${var.vps_ipv4}/32"))
    error_message = "Expected an IPv4 address."
  }
}

import {
  to = porkbun_dns_record.public
  id = "${var.record_id}_tomythical.com_A"
}

resource "porkbun_dns_record" "public" {
  domain    = "tomythical.com"
  subdomain = "jellyfin"
  type      = "A"
  content   = var.vps_ipv4
  ttl       = 600

  lifecycle {
    prevent_destroy = true
  }
}

resource "porkbun_dns_record" "invite" {
  domain    = "tomythical.com"
  subdomain = "invite"
  type      = "A"
  content   = var.vps_ipv4
  ttl       = 600

  lifecycle {
    prevent_destroy = true
  }
}

resource "porkbun_dns_record" "requests" {
  domain    = "tomythical.com"
  subdomain = "requests"
  type      = "A"
  content   = var.vps_ipv4
  ttl       = 600

  lifecycle {
    prevent_destroy = true
  }
}
