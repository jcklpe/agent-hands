[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("auth", "request")]
    [string]$Mode,

    [Parameter(Mandatory = $true)]
    [string]$RequestPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

try {
    Import-Module Microsoft.Graph.Authentication -ErrorAction Stop
    $request = Get-Content -Raw -LiteralPath $RequestPath | ConvertFrom-Json
    $scopes = @($request.scopes | ForEach-Object { [string]$_ })
    if ($scopes.Count -eq 0) {
        throw "At least one Microsoft Graph scope is required."
    }

    $connect = @{
        Scopes       = $scopes
        ContextScope = "CurrentUser"
        NoWelcome    = $true
    }
    if ($request.tenant -and [string]$request.tenant -ne "organizations") {
        $connect.TenantId = [string]$request.tenant
    }
    if ($Mode -eq "auth" -and $request.no_browser -eq $true) {
        $connect.UseDeviceCode = $true
    }

    Connect-MgGraph @connect
    $context = Get-MgContext
    if ($null -eq $context) {
        throw "Microsoft Graph authentication completed without an active context."
    }

    if (($request.PSObject.Properties.Name -contains "expected_account") -and [string]$request.expected_account -and [string]$context.Account -ine [string]$request.expected_account) {
        throw "Active Microsoft Graph account does not match this alias's expected_account. No service request was sent."
    }
    if ($Mode -eq "request" -and [string]$request.uri -notmatch '^https://graph\.microsoft\.com/(v1\.0|beta)/') {
        throw "Only the public Microsoft Graph HTTPS endpoint is supported."
    }

    if ($Mode -eq "auth") {
        [ordered]@{
            account             = $context.Account
            tenant_id           = $context.TenantId
            client_id           = $context.ClientId
            requested_scopes    = $scopes
            effective_scopes    = @($context.Scopes | Sort-Object)
        } | ConvertTo-Json -Depth 4 -Compress
        exit 0
    }

    $headers = @{}
    if ($null -ne $request.headers) {
        foreach ($property in $request.headers.PSObject.Properties) {
            $headers[$property.Name] = [string]$property.Value
        }
    }

    $invoke = @{
        Method     = [string]$request.method
        Uri        = [string]$request.uri
        OutputType = "Json"
    }
    if ($headers.Count -gt 0) {
        $invoke.Headers = $headers
    }
    if ($request.PSObject.Properties.Name -contains "input_file" -and [string]$request.input_file) {
        # File uploads send the file's raw bytes rather than a JSON body.
        $invoke.InputFilePath = [string]$request.input_file
        $invoke.ContentType = "application/octet-stream"
    } elseif ([string]$request.body) {
        $invoke.Body = [string]$request.body
        $invoke.ContentType = "application/json; charset=utf-8"
    }

    # Mutation and batch POSTs can repeat side effects after an ambiguous response; leave recovery to the capability caller.
    if ([string]$request.method -ne 'GET') {
        Set-MgRequestContext -MaxRetry 0 | Out-Null
    }

    if ($request.PSObject.Properties.Name -contains "output_file" -and [string]$request.output_file) {
        # File downloads are not JSON; Invoke-MgGraphRequest refuses them unless it writes the bytes to a file.
        $invoke.Remove("OutputType")
        $invoke.OutputFilePath = [string]$request.output_file
        Invoke-MgGraphRequest @invoke | Out-Null
        "{}"
        exit 0
    }

    $response = Invoke-MgGraphRequest @invoke
    if ($null -eq $response -or [string]$response -eq "") {
        "{}"
    } else {
        [string]$response
    }
} catch {
    # Surface only Graph's JSON error, never headers or authentication material.
    $graphError = $null
    if ($null -ne $_.ErrorDetails -and $_.ErrorDetails.Message -match '(?s)(\{"error":.*\})\s*$') {
        try { $graphError = ($Matches[1] | ConvertFrom-Json).error } catch { }
    }
    $status = $_.Exception.PSObject.Properties["ResponseStatusCode"]
    $response = $_.Exception.PSObject.Properties["Response"]
    $responseStatus = if ($null -ne $response -and $null -ne $response.Value) {
        $response.Value.PSObject.Properties["StatusCode"]
    }
    $errorCode = if ($null -ne $graphError) { $graphError.PSObject.Properties["code"] }
    if (($null -ne $status -and ($status.Value -as [int]) -eq 423) -or
        ($null -ne $responseStatus -and ($responseStatus.Value -as [int]) -eq 423) -or
        ($null -ne $errorCode -and $errorCode.Value -in @("locked", "resourceLocked", "lockMismatch"))) {
        [Console]::Error.WriteLine("AGENT_HANDS_GRAPH_LOCKED")
    }
    $message = $_.Exception.Message -replace "[\r\n]+", " "
    if ($null -ne $graphError) {
        $message += " | Graph: " + [string]$graphError.code + ": " + ([string]$graphError.message -replace "[\r\n]+", " ")
    }
    [Console]::Error.WriteLine("ERROR: Microsoft Graph PowerShell request failed: $message")
    exit 1
}
