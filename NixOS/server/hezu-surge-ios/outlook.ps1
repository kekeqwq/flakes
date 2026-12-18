param([string]$ModulePath, [ValidateSet('login', 'check', 'send')][string]$Mode)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    Import-Module $ModulePath
    # Connect-MgGraph cancels login after 120s and calls LogoutAsync (which
    # deletes the auth record) on errors, including transient network errors.
    # Use its SDK directly. The module has a separate AssemblyLoadContext.
    $null = Get-MgContext
    $core = [AppDomain]::CurrentDomain.GetAssemblies() | Where-Object {
        $_.GetName().Name -eq 'Microsoft.Graph.Authentication.Core'
    }
    $ns = 'Microsoft.Graph.PowerShell.Authentication'
    $context = (Get-Command Connect-MgGraph).ImplementingType.Assembly.GetType("$ns.AuthContext")::new()
    $context.TenantId = 'consumers'
    $context.AuthType = 'Delegated'
    $context.TokenCredentialType = 'DeviceCode'
    $context.ContextScope = 'CurrentUser'
    $context.Scopes = @('Mail.Send')
    $context.PSHostVersion = $Host.Version
    $session = $core.GetType("$ns.GraphSession")::Instance
    $session.Environment = Get-MgEnvironment -Name Global
    $helpers = $core.GetType("$ns.Core.Utilities.AuthenticationHelpers")
    $cancel = [Threading.CancellationTokenSource]::new()
    if ($Mode -ne 'login') {
        $constants = $core.GetType("$ns.Core.Constants")
        $record = Join-Path $constants::GraphDirectoryPath 'mg.authrecord.json'
        if (-not [IO.File]::Exists($record)) { exit 11 }
        $cancel.CancelAfter([TimeSpan]::FromSeconds(15))
    }
    $session.AuthContext = $helpers::AuthenticateAsync($context, $cancel.Token).GetAwaiter().GetResult()
    $ctx = Get-MgContext
    if ($ctx.AuthType -ne 'Delegated' -or $ctx.ContextScope -ne 'CurrentUser') { exit 11 }
    # Graph personal tokens are opaque: JwtHelpers can clear both properties.
    # Reject unexpected visible scopes and pin the request to the same audience
    # and single permission even when Get-MgContext cannot report the grant.
    if ($ctx.Scopes) {
        $scopes = $ctx.Scopes -replace '^https://graph\.microsoft\.com/', ''
        if ($scopes -notcontains 'Mail.Send' -or
            ($scopes -notmatch '^(Mail\.Send|openid|profile|email|offline_access)$')) { exit 12 }
    }
    $session.AuthContext.TenantId = 'consumers'
    $session.AuthContext.Scopes = @('Mail.Send')
} catch {
    # No exception text: the SDK may include account or authorization data.
    $cause = $_.Exception.GetBaseException()
    if ($cause.ErrorCode -in 'code_expired', 'expired_token', 'authentication_canceled') { exit 13 }
    if ($cause.ErrorCode -in 'authorization_declined', 'access_denied') { exit 14 }
    if ($cause -is [Net.Http.HttpRequestException] -or $cause -is [Net.Sockets.SocketException] -or
        $cause -is [TimeoutException]) { exit 15 }
    exit 10
}

if ($Mode -eq 'send') {
    try {
        # A lost response does not mean the message was not sent. Never retry
        # the non-idempotent POST automatically, including in SDK middleware.
        Set-MgRequestContext -MaxRetry 0 -ClientTimeout 15 | Out-Null
        $body = [Console]::In.ReadToEnd()
        Invoke-MgGraphRequest -Method POST -Uri 'https://graph.microsoft.com/v1.0/me/sendMail' `
            -ContentType 'application/json' -Body $body -StatusCodeVariable status | Out-Null
        if ($status -ne 202) { exit 21 }
    } catch {
        exit 20
    }
}
exit 0
