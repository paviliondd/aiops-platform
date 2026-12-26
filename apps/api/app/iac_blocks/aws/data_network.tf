# Data subnets have no route out of the VPC at all.
resource "aws_subnet" "data" {
  # Managed databases require subnets in two zones, even for a single instance.
  for_each                = { for i in range(max(2, var.zones)) : data.aws_availability_zones.available.names[i] => cidrsubnet(var.cidr, 4, i + 8) }
  vpc_id                  = aws_vpc.main.id
  availability_zone       = each.key
  cidr_block              = each.value
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.name}-data-${each.key}", Tier = "data" }
}

resource "aws_route_table" "data" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.name}-data" }
}

resource "aws_route_table_association" "data" {
  for_each       = aws_subnet.data
  subnet_id      = each.value.id
  route_table_id = aws_route_table.data.id
}
