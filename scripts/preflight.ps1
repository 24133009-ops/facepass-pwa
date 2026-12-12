# ==============================================================================
# FacePass PWA - Preflight Verification Script (READ-ONLY)
#
# PURPOSE:
# Pre-deployment validation of developer environment, AWS IAM credentials,
# SSM parameters metadata, repository hygiene, and security posture.
#
# CRITICAL SECURITY MANDATES:
# 1. READ-ONLY operations strictly.
# 2. ZERO secrets printed: Never retrieves SSM values (--with-decryption is forbidden).
# 3. Masks AWS Account ID (prints only the last 4 digits).
# 4. Exits with code 1 if any check FAILS, code 0 if all essential checks pass.
# ==============================================================================

[CmdletBinding()]
param(
    [switch]$SkipAws,
    [switch]$AllowMissingMail,
    [string]$Profile = $env:AWS_PROFILE,
    [ValidatePattern("^[a-z]{2}(-[a-z0-9]+)+-[0-9]$")]
    [string]$Region = "ap-southeast-1"
)

$ErrorActionPreference = "Continue"

$ROOT_DIR = Split-Path -Parent $PSScriptRoot
if (-not $ROOT_DIR) { $ROOT_DIR = "C:\dev\facepass-pwa" }
Set-Location -Path $ROOT_DIR

$hasFail = $false
$mailMissing = $false
$awsArgs = @("--region", $Region, "--no-cli-pager")
if ($Profile) { $awsArgs += @("--profile", $Profile) }
$env:AWS_EC2_METADATA_DISABLED = "true"

function Write-Pass([string]$name, [string]$detail) {
    Write-Host "  [PASS] " -ForegroundColor Green -NoNewline
    Write-Host ("{0,-35} : {1}" -f $name, $detail)
}

function Write-Warn([string]$name, [string]$detail) {
    Write-Host "  [WARN] " -ForegroundColor Yellow -NoNewline
    Write-Host ("{0,-35} : {1}" -f $name, $detail)
}

function Write-Fail([string]$name, [string]$detail) {
    $script:hasFail = $true
    Write-Host "  [FAIL] " -ForegroundColor Red -NoNewline
    Write-Host ("{0,-35} : {1}" -f $name, $detail)
}

Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host "                  FacePass PWA - Pre-Deployment Preflight Check                 " -ForegroundColor Cyan
Write-Host "                  Root directory: $ROOT_DIR                                     " -ForegroundColor Cyan
if ($SkipAws) {
    Write-Host "                  Mode: LOCAL ONLY (-SkipAws flag enabled)                      " -ForegroundColor Yellow
} else {
    Write-Host "                  Mode: FULL (Local + AWS IAM & SSM Verification)               " -ForegroundColor Cyan
}
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host ""

# ==============================================================================
# Part A: Tools & Local Environment Check
# ==============================================================================
Write-Host ">>> [A] Tools & Local Environment Check:" -ForegroundColor Cyan

# Require the Lambda runtime, not an arbitrary installed Python.
$runtimePython = Join-Path $ROOT_DIR "backend/.runtime-py312/python.exe"
if (Test-Path -LiteralPath $runtimePython) {
    $pyVer = (& $runtimePython --version 2>&1)
    if ($LASTEXITCODE -eq 0 -and "$pyVer" -match '^Python 3\.12\.') { Write-Pass "Python 3.12" "$pyVer" }
    else { Write-Fail "Python 3.12" "Local runtime is invalid" }
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $pyVer = (py -3.12 --version 2>&1)
    if ($LASTEXITCODE -eq 0 -and "$pyVer" -match '^Python 3\.12\.') { Write-Pass "Python 3.12" "$pyVer" }
    else { Write-Fail "Python 3.12" "Install Python 3.12 before packaging Lambda" }
} else { Write-Fail "Python 3.12" "Python 3.12 not found" }

# 2. Node.js
$nodeCheck = Get-Command node -ErrorAction SilentlyContinue
if ($nodeCheck) {
    $nodeVer = (node --version 2>&1)
    Write-Pass "Node.js" $nodeVer
} else {
    Write-Fail "Node.js" "Node.js not found in PATH"
}

# 3. npm
$npmCheck = Get-Command npm -ErrorAction SilentlyContinue
if ($npmCheck) {
    $npmVer = (npm --version 2>&1)
    Write-Pass "npm CLI" "v$npmVer"
} else {
    Write-Fail "npm" "npm not found in PATH"
}

# 4. AWS SAM CLI
$samCheck = Get-Command sam -ErrorAction SilentlyContinue
if ($samCheck) {
    $samVer = (sam --version 2>&1)
    Write-Pass "AWS SAM CLI" $samVer
} else {
    Write-Fail "AWS SAM CLI" "sam not found in PATH. Please install AWS SAM CLI."
}

# 5. AWS CLI
$awsCheck = Get-Command aws -ErrorAction SilentlyContinue
if ($awsCheck) {
    $awsVer = (aws --version 2>&1)
    Write-Pass "AWS CLI" ($awsVer -split "`n")[0].Trim()
} else {
    Write-Fail "AWS CLI" "aws not found in PATH. Please install AWS CLI v2."
}

# 6. Docker CLI & Docker Daemon
$dockerCheck = Get-Command docker -ErrorAction SilentlyContinue
if ($dockerCheck) {
    $dockerInfo = docker info 2>&1
    if ($LASTEXITCODE -eq 0) {
        $dockerVer = (docker --version 2>&1)
        Write-Pass "Docker Daemon" "$dockerVer (Daemon is running)"
    } else {
        Write-Fail "Docker Daemon" "Docker CLI exists but Docker Desktop is not running or daemon is unavailable"
    }
} else {
    Write-Fail "Docker" "docker not found in PATH. Docker is required to build Pillow Lambda layer."
}
Write-Host ""

# ==============================================================================
# Part B & C: AWS IAM Credentials & SSM Parameter Store (Skipped if -SkipAws)
# ==============================================================================
if ($SkipAws) {
    Write-Host ">>> [B & C] AWS IAM & SSM Parameter Store: SKIPPED (-SkipAws)" -ForegroundColor Yellow
    Write-Host "    (To run AWS verification, execute: powershell -ExecutionPolicy Bypass -File .\scripts\preflight.ps1)" -ForegroundColor DarkGray
    Write-Host ""
} else {
    Write-Host ">>> [B] AWS IAM Credentials & Region Check:" -ForegroundColor Cyan

    # 1. AWS_PROFILE
    if ($Profile) {
        Write-Pass "AWS profile" "Using profile '$Profile'"
    } else {
        Write-Warn "AWS_PROFILE variable" "Not set. Recommended: `$env:AWS_PROFILE = 'facepass'"
    }

    # 2. Caller Identity (IAM User check, Masked Account ID)
    $stsRaw = aws sts get-caller-identity @awsArgs --output json 2>&1
    if ($LASTEXITCODE -eq 0) {
        try {
            $sts = $stsRaw | ConvertFrom-Json
            $arn = $sts.Arn
            $acct = $sts.Account
            $maskedAcct = "****" + $acct.Substring([Math]::Max(0, $acct.Length - 4))

            if ($arn -like "*:root") {
                Write-Fail "AWS Identity" "Root identity is not accepted for deployment."
            } else {
                Write-Pass "AWS identity" "Identity authenticated (account suffix: $maskedAcct)"
            }
        } catch {
            Write-Fail "AWS Identity Parse" "Failed to parse JSON from sts get-caller-identity"
        }
    } else {
        Write-Fail "AWS Authentication" "Selected profile has no valid session. Authenticate using the official AWS CLI or lab instructions."
    }

    # 3. AWS Region check
    $profileArgs = @()
    if ($Profile) { $profileArgs = @("--profile", $Profile) }
    $regionRaw = (aws configure get region @profileArgs 2>&1)
    if ($regionRaw) {
        $currentRegion = $regionRaw.Trim()
        if ($currentRegion -eq $Region) {
            Write-Pass "AWS Region" "Matches requested region $Region"
        } else {
            Write-Warn "AWS Region" "Profile defaults to '$currentRegion'; explicit --region $Region is used for these checks."
        }
    } else {
        Write-Warn "AWS Region" "Profile has no default; explicit --region $Region is used."
    }
    Write-Host ""

    Write-Host ">>> [C] AWS SSM Parameter Store Check (READ-ONLY Metadata):" -ForegroundColor Cyan
    # READ-ONLY check: ONLY calls describe-parameters. NEVER calls get-parameter or --with-decryption!
    $ssmRaw = aws ssm describe-parameters @awsArgs --parameter-filters "Key=Name,Option=BeginsWith,Values=/facepass/gmail/" --output json 2>&1
    if ($LASTEXITCODE -eq 0) {
        try {
            $ssmJson = $ssmRaw | ConvertFrom-Json
            $params = $ssmJson.Parameters

            $userParam = $params | Where-Object { $_.Name -eq "/facepass/gmail/username" }
            $passParam = $params | Where-Object { $_.Name -eq "/facepass/gmail/app_password" }

            if ($userParam) {
                if ($userParam.Type -eq "SecureString") {
                    Write-Pass "SSM Username Param" "Found /facepass/gmail/username (Type: SecureString)"
                } else {
                    Write-Fail "SSM Username Param" "/facepass/gmail/username has Type '$($userParam.Type)', expected SecureString"
                }
            } else {
                $mailMissing = $true
                if ($AllowMissingMail) { Write-Warn "SSM Username Param" "Missing; infrastructure-only deployment requested. Mail is NOT ready." }
                else { Write-Fail "SSM Username Param" "Missing parameter /facepass/gmail/username in Parameter Store" }
            }

            if ($passParam) {
                if ($passParam.Type -eq "SecureString") {
                    Write-Pass "SSM Password Param" "Found /facepass/gmail/app_password (Type: SecureString)"
                } else {
                    Write-Fail "SSM Password Param" "/facepass/gmail/app_password has Type '$($passParam.Type)', expected SecureString"
                }
            } else {
                $mailMissing = $true
                if ($AllowMissingMail) { Write-Warn "SSM Password Param" "Missing; infrastructure-only deployment requested. Mail is NOT ready." }
                else { Write-Fail "SSM Password Param" "Missing parameter /facepass/gmail/app_password in Parameter Store" }
            }
        } catch {
            Write-Fail "SSM Parse Error" "Failed to parse describe-parameters JSON output"
        }
    } else {
        Write-Fail "SSM Parameter Store" "Failed to connect to AWS SSM Parameter Store in this region."
    }
    Write-Host ""
}

# ==============================================================================
# Part D: Repository Safety & Git Hygiene Check
# ==============================================================================
Write-Host ">>> [D] Repository Safety & Git Hygiene Check:" -ForegroundColor Cyan

# 1. Git clean status
$gitStatus = git status --porcelain 2>&1
if (-not $gitStatus) {
    Write-Pass "Git Status" "Working tree is clean"
} else {
    Write-Warn "Git Status" "Working tree has uncommitted changes"
}

# 2. .env.production.local protection
$ignoreCheck = git check-ignore frontend/.env.production.local 2>&1
if ($ignoreCheck -and $LASTEXITCODE -eq 0) {
    Write-Pass ".env.production.local" "Protected by .gitignore (will not be committed accidentally)"
} else {
    Write-Fail ".env.production.local" "Not ignored by .gitignore! High risk of secret/ID leakage."
}

# 3. Secret leak check in tracked files (excluding scripts/preflight.ps1 and README.md, building pattern from pieces)
$p1 = "AK" + "IA[0-9A-Z]{16}"
$p2 = "AS" + "IA[0-9A-Z]{16}"
$p3 = "aws_sec" + "ret_access_key"
$p4 = "BEG" + "IN [A-Z ]*PRIVATE KEY"
$regexPattern = "($p1|$p2|$p3|$p4)"

$leakRaw = git grep -l -E -I $regexPattern -- ":(exclude)scripts/preflight.ps1" ":(exclude)README.md" 2>&1
if ($LASTEXITCODE -eq 0 -and $leakRaw) {
    Write-Fail "Secret Leak Scanner" "Suspected credential pattern; affected filenames only:`n$leakRaw"
} else {
    Write-Pass "Secret Leak Scanner" "No Access Key or Private Key patterns found in tracked files"
}

# 4. samconfig.toml tracking check
$samConfigTracked = git ls-files backend/samconfig.toml samconfig.toml 2>&1
if ($samConfigTracked) {
    Write-Fail "samconfig.toml" "samconfig.toml is tracked by git! Remove it from git tracking."
} else {
    Write-Pass "samconfig.toml" "Blocked by .gitignore, not tracked by git"
}
Write-Host ""

# ==============================================================================
# Part E: Manual Security Reminders (Developer Checklist)
# ==============================================================================
Write-Host ">>> [E] Manual Security Reminders (Developer Checklist):" -ForegroundColor Cyan
Write-Host "  [i] [ ] Confirm the selected account, region, stack and permitted lab services." -ForegroundColor Yellow
Write-Host "  [i] [ ] Personal account: prepare a budget alert email; budget is not a spending cap." -ForegroundColor Yellow
Write-Host "  [i] [ ] Learner Lab: verify existing LabRole and remaining lab credit in the lab console." -ForegroundColor Yellow
Write-Host "  [i] [ ] Use short-lived sessions; never share credentials in chat or commit them." -ForegroundColor Yellow
Write-Host ""

# ==============================================================================
# Summary
# ==============================================================================
Write-Host "================================================================================" -ForegroundColor Cyan
if ($hasFail) {
    Write-Host "   PREFLIGHT RESULT: FAILED CHECKS DETECTED. Please resolve before deploying!   " -ForegroundColor Red
    Write-Host "================================================================================" -ForegroundColor Cyan
    exit 1
} else {
    if ($SkipAws) {
        Write-Host "   PREFLIGHT RESULT: LOCAL CHECKS PASSED; AWS NOT VERIFIED." -ForegroundColor Yellow
    } elseif ($mailMissing) {
        Write-Host "   PREFLIGHT RESULT: INFRASTRUCTURE CHECKS PASSED; MAIL NOT CONFIGURED." -ForegroundColor Yellow
    } else {
        Write-Host "   PREFLIGHT RESULT: CHECKS PASSED; review the changeset and run AWS smoke tests." -ForegroundColor Green
    }
    Write-Host "================================================================================" -ForegroundColor Cyan
    exit 0
}
