"""运行命令的可预期业务错误。"""


class EventError(ValueError):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


class LineupError(EventError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__("阵容需要调整：\n" + "\n".join(issue["message"] for issue in issues))
