from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from services.ai import connections as ai
from services.ai.contracts import Capabilities
from services.ai.providers import Failure
from services.auth.identity import IdentityDependency

router = APIRouter(prefix="/v2/ai")


@router.get("/capabilities")
def ai_capabilities(identity: IdentityDependency, response: Response) -> Capabilities:
    response.headers["Cache-Control"] = "no-store"
    return ai.capabilities(ai.session_for(identity))


@router.post("/connection")
async def connection(request: Request, identity: IdentityDependency, response: Response):
    session = ai.session_for(identity)
    origin = request.headers.get("origin")
    if session.personal:
        trusted = (request.url.hostname in ("localhost", "127.0.0.1", "::1") and
                   origin in (str(request.base_url).rstrip("/"), "http://localhost:5173", "http://127.0.0.1:5173"))
    else:
        trusted = (request.url.scheme == "https" and origin == str(request.base_url).rstrip("/")
                   and getattr(request.state, "browser_principal", None) == identity.principal)
    if not trusted or request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(403, "Untrusted settings request")
    response.headers["Cache-Control"] = "no-store"
    # Never echo credential inputs in FastAPI validation responses.
    try:
        if len(await request.body()) > 4096:
            raise Failure("invalid_request")
        data = await request.json()
        if not isinstance(data, dict):
            raise Failure("invalid_request")
        action = data.get("action")
        consent = data.get("consent") is True
        if action == "disconnect":
            ai.disconnect(session)
        elif action == "start":
            return {"url": ai.start_pkce(session, consent)}
        elif action == "finish":
            await run_in_threadpool(ai.finish_pkce, session, data.get("state"), data.get("code"))
        elif action == "connect" and isinstance(data.get("provider"), str):
            ai.connect(session, data["provider"], data.get("key"), consent=consent,
                       free=data.get("free_only") is True)
        else:
            raise Failure("invalid_request")
        return ai.capabilities(session)
    except Failure as exc:
        raise HTTPException(422, detail={"code": exc.reason}) from None
    except (ValueError, TypeError):
        raise HTTPException(422, "Invalid connection request") from None
