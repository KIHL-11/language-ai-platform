"""Explicit, fail-closed browser-session bootstrap and same-origin boundary."""
import os
import secrets
import threading

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from services.auth.email_login import (
    CODE_LIFETIME, LOGIN_COOKIE_NAME, BINDING_PATTERN, EmailLoginRejected, EmailLoginService, EmailLoginThrottled,
    InvalidEmailAddress, code_key_from_environment, mailer_from_environment, new_client_binding,
)
from services.auth.external_identity import (
    ExternalLoginRejected, IdentityConflict, IdentityNotLinked, ReauthenticationRequired, WeChatAccountService,
    account_identities, unlink_identity, wechat_from_environment,
)
from services.auth.identity import DeploymentMode, IdentityDependency, InvalidAuthentication, deployment_mode
from services.cloud.composition import bootstrap_cloud_storage
from services.auth.sessions import (
    ABSOLUTE_LIFETIME, COOKIE_NAME, BrowserSessionRepository,
    BrowserSessionVerifier, SessionPolicy, SessionUnavailable, csrf_token,
)

router=APIRouter()
_bootstrap_lock=threading.Lock()
# Sessionless by definition: same-origin is enforced, CSRF tokens cannot exist yet.
# WeChat completion carries its own browser-bound, single-use state; a link
# completion is additionally checked against the session that started it.
LOGIN_PATHS=frozenset({'/api/account/email/start','/api/account/email/verify','/api/account/wechat/start','/api/account/wechat/complete'})


@router.get('/deployment')
def deployment_metadata(response:Response):
    response.headers['Cache-Control']='no-store'
    return {'mode':deployment_mode().value}


def configure_browser_sessions(app, repository, policy):
    """Trusted bootstrap hook, also used by isolated tests. No HTTP injection."""
    if not isinstance(repository,BrowserSessionRepository) or not isinstance(policy,SessionPolicy):
        raise ValueError('Invalid browser session configuration')
    app.state.browser_session_repository=repository
    app.state.browser_session_policy=policy
    app.state.identity_verifier=BrowserSessionVerifier(repository)


def configure_email_login(app, service):
    """Trusted bootstrap hook for the verified email provider. No HTTP injection."""
    if not isinstance(service,EmailLoginService) or service.sessions is not getattr(app.state,'browser_session_repository',None):
        raise ValueError('Invalid email login configuration')
    app.state.email_login_service=service


def configure_wechat_login(app, service):
    """Trusted bootstrap hook for a WeChat verifier (tests: simulated only). No HTTP injection."""
    if not isinstance(service,WeChatAccountService) or service.sessions is not getattr(app.state,'browser_session_repository',None):
        raise ValueError('Invalid WeChat login configuration')
    app.state.wechat_account_service=service


def _bootstrap(app):
    with _bootstrap_lock:
        if getattr(app.state,'browser_session_policy',None) is not None: return
        dsn=os.getenv('CLOUD_SESSION_DATABASE_URL','').strip()
        origin=os.getenv('CLOUD_SESSION_ORIGIN','').strip()
        if not dsn and not origin: return
        if not dsn or not origin: raise SessionUnavailable('Incomplete cloud session configuration')
        policy=SessionPolicy(origin)
        mailer=mailer_from_environment(policy.origin)
        code_key=code_key_from_environment() if mailer is not None else None
        wechat_from_environment()
        repository=BrowserSessionRepository(dsn)
        configure_browser_sessions(app,repository,policy)
        if mailer is not None: configure_email_login(app,EmailLoginService(repository,mailer,code_key=code_key))


class BrowserSessionBoundary(BaseHTTPMiddleware):
    async def dispatch(self,request,call_next):
        try:
            if deployment_mode() is not DeploymentMode.CLOUD:
                return await call_next(request)
            _bootstrap(request.app)
            # Learning repositories: all or none, only after the DB preflight.
            # Off the event loop because the first call runs preflight queries.
            await run_in_threadpool(bootstrap_cloud_storage,request.app)
            policy=getattr(request.app.state,'browser_session_policy',None)
            if policy is None:
                return await call_next(request)  # existing protected routes remain fail closed
            # Trust the ASGI transport only. The server must disable untrusted
            # proxy header processing; no browser header can establish HTTPS.
            if request.url.scheme != 'https' or f'{request.url.scheme}://{request.headers.get("host","")}' != policy.origin:
                return JSONResponse({'detail':{'code':'session_transport_invalid'}},status_code=403)
            origin=request.headers.get('origin')
            if origin is not None and origin != policy.origin:
                return JSONResponse({'detail':{'code':'origin_rejected'}},status_code=403)
            if request.headers.get('sec-fetch-site') in ('cross-site','same-site'):
                return JSONResponse({'detail':{'code':'cross_site_rejected'}},status_code=403)
            if request.method not in ('GET','HEAD','OPTIONS'):
                if request.url.path == '/api/account/login':
                    return JSONResponse({'detail':{'code':'login_provider_not_configured'}},status_code=503)
                if origin != policy.origin:
                    return JSONResponse({'detail':{'code':'origin_required'}},status_code=403)
                if request.url.path in LOGIN_PATHS:
                    response=await call_next(request)
                    response.headers['Cache-Control']='no-store'
                    return response
                token=request.cookies.get(COOKIE_NAME,'')
                principal=await run_in_threadpool(request.app.state.identity_verifier,request)
                supplied=request.headers.get('x-csrf-token','')
                if not supplied or len(supplied)!=64 or not secrets.compare_digest(supplied,csrf_token(token)):
                    return JSONResponse({'detail':{'code':'csrf_invalid'}},status_code=403)
                request.state.browser_principal=principal
            response=await call_next(request)
            owner=getattr(request.state,'authenticated_user_id',None)
            if owner is not None:
                response.headers['X-Authenticated-User']=owner
                response.headers['Cache-Control']='private, no-store'
            if request.url.path.startswith('/api/account/'):
                response.headers['Cache-Control']='no-store'
            return response
        except InvalidAuthentication:
            return JSONResponse({'detail':{'code':'authentication_invalid'}},status_code=401)
        except (SessionUnavailable,ValueError):
            return JSONResponse({'detail':{'code':'cloud_session_unavailable'}},status_code=503)
        except HTTPException as exc:
            return JSONResponse({'detail':exc.detail},status_code=exc.status_code)


def _repository(request):
    if deployment_mode() is not DeploymentMode.CLOUD:
        raise HTTPException(status_code=503,detail='Cloud accounts are unavailable in Personal Desktop')
    repository=getattr(request.app.state,'browser_session_repository',None)
    if not isinstance(repository,BrowserSessionRepository):
        raise HTTPException(status_code=503,detail='Cloud sessions are not configured')
    return repository


@router.post('/account/login')
def login_unavailable():
    raise HTTPException(status_code=503,detail='No verified external login provider is configured')


@router.get('/account/me')
def account_me(request:Request,identity:IdentityDependency):
    _repository(request)
    service=getattr(request.app.state,'email_login_service',None)
    try: email=service.email_for(identity.authenticated_user_id) if isinstance(service,EmailLoginService) else None
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail='Session unavailable') from exc
    return {'user_id':identity.authenticated_user_id,'csrf_token':csrf_token(request.cookies.get(COOKIE_NAME,'')),'email':email}


@router.post('/account/session/rotate')
def rotate_session(request:Request,response:Response,identity:IdentityDependency):
    repository=_repository(request)
    try: token=repository.rotate(request.cookies.get(COOKIE_NAME,''))
    except InvalidAuthentication as exc: raise HTTPException(status_code=401,detail='Invalid session') from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail='Session unavailable') from exc
    from services.ai.connections import disconnect, session_for
    disconnect(session_for(identity))
    _cookie(response,token)
    return {'csrf_token':csrf_token(token)}


@router.post('/account/logout',status_code=204)
def logout(request:Request,identity:IdentityDependency):
    repository=_repository(request)
    from services.ai.connections import disconnect, session_for
    disconnect(session_for(identity))
    try: repository.revoke(request.cookies.get(COOKIE_NAME,''))
    except InvalidAuthentication as exc: raise HTTPException(status_code=401,detail='Invalid session') from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail='Session unavailable') from exc
    response=Response(status_code=204)
    response.delete_cookie(COOKIE_NAME,path='/',secure=True,httponly=True,samesite='strict')
    return response


def _cookie(response,token):
    response.set_cookie(COOKIE_NAME,token,secure=True,httponly=True,samesite='strict',path='/',max_age=int(ABSOLUTE_LIFETIME.total_seconds()))


def _email_service(request):
    _repository(request)
    service=getattr(request.app.state,'email_login_service',None)
    if not isinstance(service,EmailLoginService):
        raise HTTPException(status_code=503,detail={'code':'login_provider_not_configured','message':'Email sign-in is not configured.'})
    return service


class EmailStartRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email:str=Field(min_length=3,max_length=320)


class EmailVerifyRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    challenge_id:str=Field(min_length=36,max_length=36)
    code:str=Field(min_length=6,max_length=32,pattern=r'^[0-9A-Za-z -]+$')  # six digits, or a long code


@router.get('/account/providers')
def account_providers(request:Request,response:Response):
    response.headers['Cache-Control']='no-store'
    cloud=deployment_mode() is DeploymentMode.CLOUD
    return {'email':cloud and isinstance(getattr(request.app.state,'email_login_service',None),EmailLoginService),
            'wechat':cloud and isinstance(getattr(request.app.state,'wechat_account_service',None),WeChatAccountService)}


@router.post('/account/email/start',status_code=202)
def start_email_login(request:Request,response:Response,body:EmailStartRequest):
    service=_email_service(request)
    binding=request.cookies.get(LOGIN_COOKIE_NAME,'')
    if not BINDING_PATTERN.fullmatch(binding): binding=new_client_binding()
    try: challenge=service.start(body.email,binding)
    except InvalidEmailAddress as exc: raise HTTPException(status_code=422,detail={'code':'email_invalid','message':'Enter a valid email address.'}) from exc
    except EmailLoginThrottled as exc:
        raise HTTPException(status_code=429,detail={'code':'email_login_throttled','retry_after':exc.retry_after},headers={'Retry-After':str(exc.retry_after)}) from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail={'code':'email_login_unavailable'}) from exc
    response.set_cookie(LOGIN_COOKIE_NAME,binding,secure=True,httponly=True,samesite='strict',path='/',max_age=int(CODE_LIFETIME.total_seconds()))
    now=service.sessions._now()
    return {'challenge_id':challenge.challenge_id,'expires_in':int((challenge.expires_at-now).total_seconds()),
            'resend_after':int((challenge.resend_after-now).total_seconds())}


@router.post('/account/email/verify')
def verify_email_login(request:Request,response:Response,body:EmailVerifyRequest):
    service=_email_service(request)
    # The previous session is revoked in the login transaction, or no session is issued.
    try: login=service.verify(body.challenge_id,body.code,request.cookies.get(LOGIN_COOKIE_NAME,''),replaces=request.cookies.get(COOKIE_NAME,''))
    except EmailLoginRejected as exc: raise HTTPException(status_code=400,detail={'code':'email_code_invalid','message':'The code is invalid or has expired.'}) from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail={'code':'email_login_unavailable'}) from exc
    _cookie(response,login.session_token)
    response.delete_cookie(LOGIN_COOKIE_NAME,path='/',secure=True,httponly=True,samesite='strict')
    return {'user_id':login.owner_user_id,'csrf_token':csrf_token(login.session_token),'created_account':login.created_account}


@router.post('/account/sessions/revoke-all',status_code=204)
def revoke_all_sessions(request:Request,identity:IdentityDependency):
    repository=_repository(request)
    from services.ai.connections import disconnect, session_for
    disconnect(session_for(identity), everywhere=True)
    try: repository.revoke_all(identity.authenticated_user_id)
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail='Session unavailable') from exc
    response=Response(status_code=204)
    response.delete_cookie(COOKIE_NAME,path='/',secure=True,httponly=True,samesite='strict')
    return response


def _throttled(exc):
    return HTTPException(status_code=429,detail={'code':'email_login_throttled','retry_after':exc.retry_after},headers={'Retry-After':str(exc.retry_after)})


class ReauthStartRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email:str|None=Field(default=None,min_length=3,max_length=320)  # one of the account's own addresses


@router.post('/account/reauth/email/start',status_code=202)
def start_email_reauth(request:Request,identity:IdentityDependency,body:ReauthStartRequest|None=None):
    service=_email_service(request)
    try: challenge=service.start_reauth(request.cookies.get(COOKIE_NAME,''),body.email if body else None)
    except (EmailLoginRejected,InvalidEmailAddress) as exc: raise HTTPException(status_code=422,detail={'code':'email_identity_missing'}) from exc
    except InvalidAuthentication as exc: raise HTTPException(status_code=401,detail='Invalid session') from exc
    except EmailLoginThrottled as exc: raise _throttled(exc) from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail={'code':'email_login_unavailable'}) from exc
    now=service.sessions._now()
    return {'challenge_id':challenge.challenge_id,'email':challenge.email,'expires_in':int((challenge.expires_at-now).total_seconds()),
            'resend_after':int((challenge.resend_after-now).total_seconds())}


@router.post('/account/reauth/email/verify')
def verify_email_reauth(request:Request,body:EmailVerifyRequest,identity:IdentityDependency):
    service=_email_service(request)
    try: until=service.verify_reauth(body.challenge_id,body.code,request.cookies.get(COOKIE_NAME,''))
    except EmailLoginRejected as exc: raise HTTPException(status_code=400,detail={'code':'email_code_invalid','message':'The code is invalid or has expired.'}) from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail={'code':'email_login_unavailable'}) from exc
    return {'reauthenticated_for':int((until-service.sessions._now()).total_seconds())}


def _wechat_service(request):
    _repository(request)
    service=getattr(request.app.state,'wechat_account_service',None)
    if not isinstance(service,WeChatAccountService):
        raise HTTPException(status_code=503,detail={'code':'login_provider_not_configured','message':'WeChat sign-in is not configured.'})
    return service


def _account_error(exc):
    if isinstance(exc,ReauthenticationRequired):
        return HTTPException(status_code=428,detail={'code':'reauthentication_required','message':'Confirm your email address first.'})
    if isinstance(exc,IdentityConflict):
        status=409 if exc.code in ('identity_conflict','provider_already_linked','email_in_use') else 422
        return HTTPException(status_code=status,detail={'code':exc.code})
    if isinstance(exc,IdentityNotLinked):
        return HTTPException(status_code=409,detail={'code':'wechat_not_linked','message':'Sign in with email, then link WeChat in account settings.'})
    if isinstance(exc,InvalidAuthentication):
        return HTTPException(status_code=401,detail='Invalid session')
    if isinstance(exc,ExternalLoginRejected):
        return HTTPException(status_code=400,detail={'code':'wechat_callback_invalid','message':'The WeChat sign-in could not be confirmed.'})
    return HTTPException(status_code=503,detail={'code':'wechat_login_unavailable'})


class WeChatCompleteRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    code:str=Field(min_length=8,max_length=128)
    state:str=Field(min_length=43,max_length=43)


class LinkRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    confirm:str=Field(max_length=32)


class UnlinkRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    provider:str=Field(max_length=32)
    confirm:str=Field(max_length=32)


def _login_binding(request,response):
    binding=request.cookies.get(LOGIN_COOKIE_NAME,'')
    if not BINDING_PATTERN.fullmatch(binding): binding=new_client_binding()
    response.set_cookie(LOGIN_COOKIE_NAME,binding,secure=True,httponly=True,samesite='strict',path='/',max_age=int(CODE_LIFETIME.total_seconds()))
    return binding


@router.post('/account/wechat/start')
def start_wechat_login(request:Request,response:Response):
    service=_wechat_service(request)
    try: url=service.start_login(_login_binding(request,response))
    except (SessionUnavailable,EmailLoginRejected) as exc: raise _account_error(exc) from exc
    return {'authorization_url':url}


@router.post('/account/wechat/link/start')
def start_wechat_link(request:Request,response:Response,body:LinkRequest,identity:IdentityDependency):
    service=_wechat_service(request)
    try: url=service.start_link(request.cookies.get(COOKIE_NAME,''),_login_binding(request,response),body.confirm)
    except (ReauthenticationRequired,IdentityConflict,InvalidAuthentication,SessionUnavailable) as exc: raise _account_error(exc) from exc
    return {'authorization_url':url}


@router.post('/account/wechat/complete')
def complete_wechat(request:Request,response:Response,body:WeChatCompleteRequest):
    service=_wechat_service(request)
    try: login=service.complete(body.code,body.state,request.cookies.get(LOGIN_COOKIE_NAME,''),request.cookies.get(COOKIE_NAME,''))
    except (ExternalLoginRejected,IdentityConflict,IdentityNotLinked,ReauthenticationRequired,InvalidAuthentication,SessionUnavailable) as exc:
        raise _account_error(exc) from exc
    response.delete_cookie(LOGIN_COOKIE_NAME,path='/',secure=True,httponly=True,samesite='strict')
    if login is None: return {'purpose':'link'}
    _cookie(response,login.session_token)
    return {'purpose':'login','user_id':login.owner_user_id,'csrf_token':csrf_token(login.session_token)}


@router.get('/account/identities')
def identities(request:Request,identity:IdentityDependency):
    repository=_repository(request)
    try: linked,remaining=account_identities(repository,request.cookies.get(COOKIE_NAME,''))
    except InvalidAuthentication as exc: raise HTTPException(status_code=401,detail='Invalid session') from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail='Session unavailable') from exc
    return {'identities':[{'provider':item.provider,'label':item.label,'linked_at':item.linked_at.isoformat()} for item in linked],
            'reauthenticated_for':remaining,
            'wechat_available':isinstance(getattr(request.app.state,'wechat_account_service',None),WeChatAccountService)}


@router.post('/account/identities/unlink',status_code=204)
def unlink_route(request:Request,body:UnlinkRequest,identity:IdentityDependency):
    repository=_repository(request)  # works even if WeChat sign-in is switched off later
    try: unlink_identity(repository,request.cookies.get(COOKIE_NAME,''),body.provider,body.confirm)
    except (ReauthenticationRequired,IdentityConflict,InvalidAuthentication,SessionUnavailable) as exc: raise _account_error(exc) from exc
    return Response(status_code=204)


class EmailClaimRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email:str=Field(min_length=3,max_length=320)
    replaces:str|None=Field(default=None,min_length=3,max_length=320)
    confirm:str=Field(max_length=32)


@router.post('/account/email/claim/start',status_code=202)
def start_email_claim(request:Request,body:EmailClaimRequest,identity:IdentityDependency):
    service=_email_service(request)
    try: challenge=service.start_claim(request.cookies.get(COOKIE_NAME,''),body.email,body.replaces,body.confirm)
    except InvalidEmailAddress as exc: raise HTTPException(status_code=422,detail={'code':'email_invalid','message':'Enter a valid email address.'}) from exc
    except EmailLoginThrottled as exc: raise _throttled(exc) from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail={'code':'email_login_unavailable'}) from exc
    except (ReauthenticationRequired,IdentityConflict,InvalidAuthentication) as exc: raise _account_error(exc) from exc
    now=service.sessions._now()
    return {'challenge_id':challenge.challenge_id,'expires_in':int((challenge.expires_at-now).total_seconds()),
            'resend_after':int((challenge.resend_after-now).total_seconds())}


@router.post('/account/email/claim/verify')
def verify_email_claim(request:Request,body:EmailVerifyRequest,identity:IdentityDependency):
    service=_email_service(request)
    try: kind,notice=service.verify_claim(body.challenge_id,body.code,request.cookies.get(COOKIE_NAME,''))
    except EmailLoginRejected as exc: raise HTTPException(status_code=400,detail={'code':'email_code_invalid','message':'The code is invalid or has expired.'}) from exc
    except SessionUnavailable as exc: raise HTTPException(status_code=503,detail={'code':'email_login_unavailable'}) from exc
    except (ReauthenticationRequired,IdentityConflict,InvalidAuthentication) as exc: raise _account_error(exc) from exc
    return {'result':kind,'notice':notice}
