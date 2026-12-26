data "aws_iam_policy_document" "app_cache" {
  statement {
    actions   = ["elasticache:Connect"]
    resources = [aws_elasticache_replication_group.main.arn, aws_elasticache_user.app.arn]
  }
}

resource "aws_iam_role_policy" "app_cache" {
  name   = "connect-to-cache"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app_cache.json
}
