param(
    [Parameter(Position = 0)]
    [ValidateSet("up", "up-gpu", "down", "logs", "lint", "test", "branch-check")]
    [string]$Command = "branch-check"
)

$ErrorActionPreference = "Stop"

switch ($Command) {
    "branch-check" {
        $branch = git branch --show-current
        Write-Host "Current branch: $branch" -ForegroundColor Cyan
        if ($branch -ne "dev") {
            Write-Warning "MVP v1 work must remain on the 'dev' branch!"
        }
        git status -sb
    }
    "up" {
        docker compose --env-file .env.local up -d --build
    }
    "up-gpu" {
        docker compose --env-file .env.local --profile gpu up -d --build
    }
    "down" {
        docker compose down
    }
    "logs" {
        docker compose logs -f --tail=100
    }
    "lint" {
        ruff check backend worker
    }
    "test" {
        pytest
    }
}
