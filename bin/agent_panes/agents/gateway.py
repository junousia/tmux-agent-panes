"""Optional A2A 1.0 SDK adapter. Imported only by hr agent serve."""
import asyncio
import hmac
import sqlite3

from a2a.helpers.proto_helpers import new_task_from_user_message, new_text_message
from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCard, Part, Role
from a2a.utils.errors import InvalidParamsError, TaskNotCancelableError
from google.protobuf.json_format import ParseDict
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
import uvicorn

from agent_panes.agents import gateway_mail
from agent_panes.shared.errors import Failure


class Executor(AgentExecutor):
    def __init__(self, entry, execute):
        self.entry = entry
        self.execute_api = execute
        self.seen = set()

    async def execute(self, context, event_queue):
        msg = context.message
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        if (context.current_task or not msg.message_id or msg.message_id in self.seen
                or len(self.seen) >= 1000 or msg.role != Role.ROLE_USER or not msg.parts
                or any(not part.text for part in msg.parts)):
            raise InvalidParamsError(message="Expected a new text request with a unique ID.")
        self.seen.add(msg.message_id)
        await event_queue.enqueue_event(new_task_from_user_message(msg))
        try:
            mid = await gateway_mail.deliver(self.entry, context.get_user_input(), self.execute_api)
            await updater.start_work()
            for _ in range(900):
                await asyncio.sleep(2)
                result = await asyncio.to_thread(gateway_mail.status, self.entry, mid)
                if result["state"] != "open":
                    text = result["result"]["text"]
                    if result["state"] == "done":
                        await updater.add_artifact([Part(text=text)])
                        await updater.complete()
                    else:
                        await updater.failed(new_text_message(text))
                    return
            await updater.failed(new_text_message("Timed out. The local request may still be open."))
        except (Failure, OSError, sqlite3.Error):
            await updater.failed(new_text_message("Check the local mailbox and binding before retrying."))

    async def cancel(self, context, event_queue):
        raise TaskNotCancelableError()


def application(entry, document, token, execute):
    card = ParseDict(document, AgentCard())
    handler = DefaultRequestHandler(agent_executor=Executor(entry, execute),
                                    task_store=InMemoryTaskStore(), agent_card=card)
    app = Starlette(routes=create_agent_card_routes(card) + create_jsonrpc_routes(handler, rpc_url="/a2a"))
    expected = ("Bearer " + token).encode()

    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            request = Request(scope, receive)
            if request.url.hostname != "127.0.0.1":
                return await Response(status_code=400)(scope, receive, send)
            if request.url.path != "/.well-known/agent-card.json":
                if not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected):
                    return await Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
                length = request.headers.get("content-length", "")
                if not length.isdecimal() or len(length) > 6 or int(length) > 262144:
                    return await Response(status_code=413)(scope, receive, send)
        await app(scope, receive, send)
    return guarded


def serve(entry, document, token, execute, port):
    uvicorn.run(application(entry, document, token, execute), host="127.0.0.1", port=port,
                proxy_headers=False, access_log=False, ws="none")
