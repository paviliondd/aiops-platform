variable "app_port" {
  description = "Port the application listens on."
  type        = number
}

variable "app_count" {
  description = "Number of servers that always run."
  type        = number
}

variable "machine_type" {
  type = string
}

variable "admin_ssh_public_key" {
  description = "Azure requires a key at creation. SSH stays closed in the network; use the Run Command feature or a bastion."
  type        = string
  validation {
    condition     = can(regex("^(ssh-rsa|ssh-ed25519) ", var.admin_ssh_public_key))
    error_message = "Enter an OpenSSH public key."
  }
}

resource "azurerm_linux_virtual_machine_scale_set" "app" {
  name                            = "${var.name}-app"
  location                        = azurerm_resource_group.main.location
  resource_group_name             = azurerm_resource_group.main.name
  sku                             = var.machine_type
  instances                       = var.app_count
  zones                           = local.zones
  zone_balance                    = length(local.zones) > 1
  admin_username                  = "azureadmin"
  disable_password_authentication = true
  # Needs the EncryptionAtHost feature registered once per subscription.
  encryption_at_host_enabled   = true
  secure_boot_enabled          = true
  vtpm_enabled                 = true
  upgrade_mode                 = "Manual"
  extension_operations_enabled = true
  tags                         = local.tags

  # Replace this with your own start-up script. It serves a health page so the gateway has a target.
  custom_data = base64encode(<<-EOT
    #!/bin/bash
    set -euo pipefail
    mkdir -p /srv/app
    echo ok > /srv/app/health
    cat > /etc/systemd/system/app.service <<'UNIT'
    [Unit]
    After=network-online.target
    [Service]
    ExecStart=/usr/bin/python3 -m http.server ${var.app_port} --directory /srv/app
    DynamicUser=yes
    ProtectSystem=strict
    Restart=always
    [Install]
    WantedBy=multi-user.target
    UNIT
    systemctl daemon-reload
    systemctl enable --now app
  EOT
  )

  admin_ssh_key {
    username   = "azureadmin"
    public_key = var.admin_ssh_public_key
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
  }

  network_interface {
    name    = "main"
    primary = true
    ip_configuration {
      #if lb
      name                                         = "main"
      primary                                      = true
      subnet_id                                    = azurerm_subnet.app.id
      application_gateway_backend_address_pool_ids = [one(azurerm_application_gateway.main.backend_address_pool).id]
      #else
      name      = "main"
      primary   = true
      subnet_id = azurerm_subnet.app.id
      #endif
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }

  boot_diagnostics {}

  lifecycle {
    ignore_changes = [instances]
  }
}
