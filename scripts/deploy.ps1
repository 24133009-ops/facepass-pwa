[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$StackName,
    [string]$Profile = 'facepass-lab',
    [ValidatePattern('^[a-z]{2}(-[a-z0-9]+)+-[0-9]$')][string]$Region = 'us-east-1',
    [ValidateSet('LearnerLab','Personal')][string]$Target = 'LearnerLab',
    [ValidateSet('CloudFront','ApiGateway')][string]$Hosting = 'CloudFront',
    [ValidateSet('dev','staging','prod')][string]$Stage = 'dev',
    [string]$BudgetEmail,
    [switch]$AllowMissingMail,
    [switch]$Execute
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repoRoot
$env:SAM_CLI_TELEMETRY = '0'
$env:APPDATA = Join-Path $env:TEMP 'facepass-sam-local'
$env:AWS_EC2_METADATA_DISABLED = 'true'
$awsArgs = @('--profile',$Profile,'--region',$Region,'--no-cli-pager')
$samArgs = @('--profile',$Profile,'--region',$Region)
$python = Join-Path $repoRoot 'backend/.runtime-py312/python.exe'
$pythonPrefix = @()
if (-not (Test-Path -LiteralPath $python)) { $python = 'py'; $pythonPrefix = @('-3.12') }
$buildImage = 'public.ecr.aws/sam/build-python3.12@sha256:c0f06b647c1945ab5e3709ecc0b503385a0d87155ae6172dc5985e9db9ebbb07'

function Invoke-Checked([string]$File, [string[]]$Arguments) {
    $resolvedFile = (Get-Command $File -CommandType Application -ErrorAction Stop).Source
    $previousPreference = $ErrorActionPreference
    try {
        # Windows PowerShell 5.1 treats native stderr as ErrorRecord objects.
        # SAM/npm progress on stderr must not abort a successful command.
        $ErrorActionPreference = 'Continue'
        & $resolvedFile @Arguments 2>&1 | ForEach-Object { Write-Host ("$_" -replace '\b[0-9]{12}\b','[ACCOUNT]') }
        $nativeExitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($nativeExitCode -ne 0) { throw "Step failed: $File" }
}

$dirty = @(git status --porcelain)
if ($dirty.Count -gt 0) { throw 'Commit/review the release first; deployment requires a clean working tree.' }
$commit = git rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Cannot identify release commit.' }
$identityRaw = aws sts get-caller-identity @awsArgs --output json
if ($LASTEXITCODE -ne 0) { throw 'Sign into the selected AWS CLI profile first.' }
$identity = $identityRaw | ConvertFrom-Json
if ($identity.Arn -like '*:root') { throw 'Root credentials are not accepted.' }
if ($Target -eq 'Personal' -and $Hosting -ne 'CloudFront') { throw 'Personal-account hosting uses the canonical CloudFront template.' }
if ($Target -eq 'LearnerLab' -and $identity.Arn -notmatch ':assumed-role/voclabs/') { throw 'The selected identity is not the expected Learner Lab session.' }
& (Join-Path $PSScriptRoot 'preflight.ps1') -Profile $Profile -Region $Region -AllowMissingMail:$AllowMissingMail
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed; do not deploy stale artifacts.' }

$overrides = @("Stage=$Stage", "ReleaseCommit=$commit", "ApiConnectOrigin=https://*.execute-api.$Region.amazonaws.com")
$sourceTemplate = Join-Path $repoRoot 'backend/template.yaml'
if ($Target -eq 'LearnerLab') {
    $roleArn = aws iam get-role --role-name LabRole @awsArgs --query Role.Arn --output text
    if ($LASTEXITCODE -ne 0 -or $roleArn -notmatch '^arn:[a-z-]+:iam::[0-9]{12}:role/') { throw 'Cannot verify the existing LabRole; check lab permissions.' }
    $labHosting = if ($Hosting -eq 'ApiGateway') { 'api-gateway' } else { 'cloudfront' }
    Invoke-Checked $python ($pythonPrefix + @('-B','scripts/prepare_lab_template.py','--region',$Region,'--hosting',$labHosting))
    $sourceTemplate = Join-Path $repoRoot 'backend/.aws-sam/lab-template.yaml'
    $overrides += @("ExistingLambdaRoleArn=$roleArn", 'EnableBudget=false')
} else {
    if ([string]::IsNullOrWhiteSpace($BudgetEmail)) { throw 'BudgetEmail is required for a personal-account deployment.' }
    $overrides += @('EnableBudget=true', "AlertNotificationEmail=$BudgetEmail")
}
$buildRoot = Join-Path $repoRoot 'backend/.aws-sam/release-build'
Invoke-Checked 'sam' (@('validate','--lint','--template-file',$sourceTemplate) + $samArgs)
Invoke-Checked 'sam' @('build','--use-container','--build-image',$buildImage,'--template-file',$sourceTemplate,'--build-dir',$buildRoot)
$deployArgs = @('deploy','--template-file',(Join-Path $buildRoot 'template.yaml'),'--stack-name',$StackName,
    '--resolve-s3','--capabilities','CAPABILITY_IAM','--no-confirm-changeset','--no-fail-on-empty-changeset','--parameter-overrides') + $overrides + $samArgs
if (-not $Execute) { $deployArgs += '--no-execute-changeset' }
Invoke-Checked 'sam' $deployArgs
if (-not $Execute) {
    Write-Host 'Change set prepared only. Review CloudFormation events/resources before running with -Execute.'
    return
}

$stackRaw = aws cloudformation describe-stacks --stack-name $StackName @awsArgs --output json
if ($LASTEXITCODE -ne 0) { throw 'Cannot read deployment outputs.' }
$stack = $stackRaw | ConvertFrom-Json
$outputs = @{}
foreach ($output in $stack.Stacks[0].Outputs) { $outputs[$output.OutputKey] = $output.OutputValue }
foreach ($name in @('ApiUrl','UserPoolId','UserPoolClientId','FrontendBucketName','PhotoBucketName','ReleaseCommit')) {
    if ([string]::IsNullOrWhiteSpace($outputs[$name])) { throw "Missing stack output: $name" }
}
if ($outputs.FrontendBucketName -eq $outputs.PhotoBucketName -or $outputs.ReleaseCommit -ne $commit) { throw 'Stack outputs do not match the release.' }

if ($Hosting -eq 'ApiGateway') {
    if ($outputs.FrontendUrl -ne $outputs.ApiUrl) { throw 'API-hosted frontend origin does not match the API output.' }
    # Use a plain parameter for the exact origin to avoid an API/Lambda/S3 dependency cycle.
    # The initial deployment only permits localhost; narrow CSP and enable this HTTPS origin now.
    $exactOverrides = @($overrides | Where-Object { $_ -notlike 'ApiConnectOrigin=*' })
    $exactOverrides += @("ApiConnectOrigin=$($outputs.ApiUrl)", "FrontendOrigin=$($outputs.FrontendUrl)")
    $originDeployArgs = @('deploy','--template-file',(Join-Path $buildRoot 'template.yaml'),'--stack-name',$StackName,
        '--resolve-s3','--capabilities','CAPABILITY_IAM','--no-confirm-changeset','--no-fail-on-empty-changeset','--parameter-overrides') + $exactOverrides + $samArgs
    Invoke-Checked 'sam' $originDeployArgs
    $webUrl = $outputs.FrontendUrl
} else {
    foreach ($name in @('DistributionId','CloudFrontDomain')) {
        if ([string]::IsNullOrWhiteSpace($outputs[$name])) { throw "Missing stack output: $name" }
    }
    $webUrl = 'https://' + $outputs.CloudFrontDomain
}

$frontend = Join-Path $repoRoot 'frontend'
$oldEnv = @{}
$buildEnv = @{VITE_USE_MOCK='false';VITE_API_URL=$outputs.ApiUrl;VITE_COGNITO_REGION=$Region;
    VITE_COGNITO_CLIENT_ID=$outputs.UserPoolClientId;VITE_ATTENDANCE_TRANSPORT='batch'}
try {
    foreach ($name in $buildEnv.Keys) { $oldEnv[$name] = [Environment]::GetEnvironmentVariable($name); [Environment]::SetEnvironmentVariable($name,$buildEnv[$name]) }
    Set-Location -LiteralPath $frontend
    Invoke-Checked 'npm.cmd' @('ci','--no-fund')
    Invoke-Checked 'npm.cmd' @('run','build')
    $release = @{commit=$commit;apiUrl=$outputs.ApiUrl;builtAt=[DateTime]::UtcNow.ToString('o')}
    [IO.File]::WriteAllText((Join-Path $frontend 'dist/_release.json'),($release | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    Invoke-Checked 'aws' (@('s3','sync','dist/',("s3://"+$outputs.FrontendBucketName+'/'),'--delete') + $awsArgs)
    foreach ($file in @('index.html','sw.js','manifest.webmanifest','_release.json')) {
        $mime = switch ($file) { 'index.html' {'text/html; charset=utf-8'} 'sw.js' {'application/javascript'} 'manifest.webmanifest' {'application/manifest+json'} default {'application/json'} }
        Invoke-Checked 'aws' (@('s3','cp',"dist/$file",("s3://"+$outputs.FrontendBucketName+"/$file"),'--content-type',$mime,'--cache-control','no-cache') + $awsArgs)
    }
    if ($Hosting -eq 'CloudFront') {
        $invalidationId = aws cloudfront create-invalidation --distribution-id $outputs.DistributionId --paths '/*' @awsArgs --query Invalidation.Id --output text
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($invalidationId)) { throw 'Cannot invalidate the frontend cache.' }
        Invoke-Checked 'aws' (@('cloudfront','wait','distribution-deployed','--id',$outputs.DistributionId) + $awsArgs)
        Invoke-Checked 'aws' (@('cloudfront','wait','invalidation-completed','--distribution-id',$outputs.DistributionId,'--id',$invalidationId) + $awsArgs)
    }
    Write-Host "Frontend URL: $webUrl"
    Set-Location -LiteralPath $repoRoot
    Invoke-Checked $python ($pythonPrefix + @('-B','scripts/smoke_aws.py','--web-url',$webUrl,'--api-url',$outputs.ApiUrl,
        '--expected-commit',$commit,'--output','backend/.aws-sam/aws-smoke.json'))
    if ($AllowMissingMail) { Write-Host 'Infrastructure and HTTPS checks completed. Gmail configuration and real mail delivery still require verification.' }
} finally {
    foreach ($name in $oldEnv.Keys) { [Environment]::SetEnvironmentVariable($name,$oldEnv[$name]) }
    Set-Location -LiteralPath $repoRoot
}
