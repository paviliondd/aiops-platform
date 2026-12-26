variable "app_max" {
  description = "Maximum number of servers."
  type        = number
}

resource "azurerm_monitor_autoscale_setting" "app" {
  name                = "${var.name}-cpu"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  target_resource_id  = azurerm_linux_virtual_machine_scale_set.app.id
  tags                = local.tags

  profile {
    name = "cpu"
    capacity {
      default = var.app_count
      minimum = var.app_count
      maximum = var.app_max
    }

    dynamic "rule" {
      for_each = { Increase = { operator = "GreaterThan", threshold = 65 }, Decrease = { operator = "LessThan", threshold = 30 } }
      content {
        metric_trigger {
          metric_name        = "Percentage CPU"
          metric_resource_id = azurerm_linux_virtual_machine_scale_set.app.id
          time_grain         = "PT1M"
          statistic          = "Average"
          time_window        = "PT5M"
          time_aggregation   = "Average"
          operator           = rule.value.operator
          threshold          = rule.value.threshold
        }
        scale_action {
          direction = rule.key
          type      = "ChangeCount"
          value     = "1"
          cooldown  = "PT5M"
        }
      }
    }
  }
}
