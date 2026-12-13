from .confluence import ConfluenceConnector
from .jira import JiraConnector
from .servicenow import ServiceNowConnector
from .teams import TeamsConnector

CONNECTORS = {
    c.name: c
    for c in (ConfluenceConnector(), JiraConnector(), ServiceNowConnector(), TeamsConnector())
}
