param(
    [ValidateSet('Validate', 'Package', 'Test', 'Consumers', 'Website')]
    [string] $Stage = 'Validate',
    [ValidateRange(1,16)][int] $Threads = 4,
    [switch] $IncludeLiveInfrastructure,
    [string] $Tests,
    [string] $IntegrationTests
)

$ErrorActionPreference = 'Stop'
$releaseRoot = $PSScriptRoot
[xml] $versionerPom = Get-Content -LiteralPath (Join-Path $releaseRoot 'GuicedEE/bom/Versioner/pom.xml') -Raw
$releaseVersion = [string] $versionerPom.project.version
$releaseOutput = Join-Path $releaseRoot "target/release-$releaseVersion"
New-Item -ItemType Directory -Force -Path $releaseOutput | Out-Null

# Include the versioner in the same reactor as its BOM imports so unpublished
# release coordinates resolve locally. No deployment or clean lifecycle is used.
[xml] $builder = Get-Content -LiteralPath (Join-Path $releaseRoot 'pom.xml') -Raw
$releaseModules = @()
foreach ($profileName in @('guicedee-boms', 'services', 'guicedee', 'guicedee-native')) {
    $profile = $builder.project.profiles.profile | Where-Object { $_.id -eq $profileName }
    $releaseModules += @($profile.subprojects.subproject)
}
$releaseModules = @($releaseModules | Select-Object -Unique)
$releaseBuildModules = $releaseModules
$releaseModules = @((& python (Join-Path $releaseRoot 'publish-guicedee-release.py') inventory) | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0) { throw 'Could not enumerate the release inventory' }
if ($Stage -eq 'Consumers') {
    $releaseModules = @()
    foreach ($profileName in @('jwebmp-boms', 'jwebmp', 'entityassist', 'activity-master')) {
        $profile = $builder.project.profiles.profile | Where-Object { $_.id -eq $profileName }
        $releaseModules += @($profile.subprojects.subproject)
    }
    $releaseModules = @($releaseModules | Select-Object -Unique)
    $releaseBuildModules = $releaseModules
}
$moduleXml = ($releaseBuildModules | ForEach-Object {
    $absoluteModule = (Join-Path $releaseRoot $_).Replace('\', '/')
    '<subproject>' + [System.Security.SecurityElement]::Escape($absoluteModule) + '</subproject>'
}) -join "`n"
$reactorName = if ($Stage -eq 'Consumers') { 'consumers.xml' } else { 'reactor.xml' }
$reactor = Join-Path $releaseOutput $reactorName
$reactorXml = @"
<project xmlns="http://maven.apache.org/POM/4.1.0">
  <modelVersion>4.1.0</modelVersion>
  <groupId>guiced.net.build</groupId>
  <artifactId>release-verification</artifactId>
  <version>$releaseVersion</version>
  <packaging>pom</packaging>
  <subprojects>$moduleXml</subprojects>
</project>
"@
[System.IO.File]::WriteAllText($reactor, $reactorXml)
$releaseArgs = @('-B', '-ntp', '-f', $reactor,
    '-Dcentral.publishing.skip=true', '-Dmaven.deploy.skip=true',
    '-Dmaven.test.failure.ignore=false', '-DreuseForks=false')
if (-not $IncludeLiveInfrastructure) {
    # These tests require the separately deployed Kubernetes demo and NodePort.
    $releaseArgs += '-DexcludedGroups=kubernetes'
}
switch ($Stage) {
    'Validate' { $releaseArgs += 'validate' }
    'Package' { $releaseArgs += @('install', '-T', "$Threads", '-DskipTests', '-Dmaven.jar.forceCreation=true') }
    'Consumers' { $releaseArgs += @('install', '-DskipTests', '-Dmaven.javadoc.skip=true', '-Djwebmp.angular.docker=false') }
    # Shaded services acquire their JPMS descriptors in package, so a full
    # reactor must reach verify before downstream modules can run their tests.
    # Install the exact post-verify JARs; shade can change ZIP bytes during verify.
    'Test' { $releaseArgs += @('install', '-fae', '-Dmaven.javadoc.skip=true', '-Dmaven.jar.forceCreation=true') }
    'Website' {
        $releaseArgs = @('-B', '-ntp', '-f', (Join-Path $releaseRoot 'GuicedEE/website/pom.xml'),
            'install', '-Dcentral.publishing.skip=true', '-Dmaven.deploy.skip=true',
            '-Djwebmp.angular.docker=false')
    }
}
if ($Stage -eq 'Test' -and $Tests) {
    $releaseArgs += @("-Dtest=$Tests", '-Dsurefire.failIfNoSpecifiedTests=false')
}
if ($Stage -eq 'Test' -and $IntegrationTests) {
    $releaseArgs += @("-Dit.test=$IntegrationTests", '-Dfailsafe.failIfNoSpecifiedTests=false')
}
$testStarted = Get-Date
if ($Stage -eq 'Package') {
    # Shade uses the project JAR as its first input. Reusing an earlier shaded JAR
    # at the same release version can retain old dependency classes and sources.
    # Preserve generated inputs in a separate archive before rebuilding them.
    $archiveRoot = Join-Path $releaseOutput ('previous-artifacts/' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfff'))
    $workspacePrefix = [System.IO.Path]::GetFullPath($releaseRoot).TrimEnd([System.IO.Path]::DirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
    foreach ($module in $releaseModules) {
        [xml] $modulePom = Get-Content -LiteralPath (Join-Path $releaseRoot "$module/pom.xml") -Raw
        if ($modulePom.project.packaging -eq 'pom') { continue }
        $moduleVersion = [string] $modulePom.project.version
        if (-not $moduleVersion) { $moduleVersion = [string] $modulePom.project.parent.version }
        $artifactId = [string] $modulePom.project.artifactId
        $moduleTarget = [System.IO.Path]::GetFullPath((Join-Path $releaseRoot "$module/target"))
        $archiveTarget = [System.IO.Path]::GetFullPath((Join-Path $archiveRoot $module))
        if (-not $moduleTarget.StartsWith($workspacePrefix, [StringComparison]::OrdinalIgnoreCase) -or
            -not $archiveTarget.StartsWith($workspacePrefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Generated artifact archive escapes the workspace: $module"
        }
        foreach ($generatedName in @("$artifactId-$moduleVersion.jar", "$artifactId-$moduleVersion-sources.jar",
                "$artifactId-$moduleVersion-javadoc.jar", 'source-output')) {
            $generatedPath = [System.IO.Path]::GetFullPath((Join-Path $moduleTarget $generatedName))
            if (-not $generatedPath.StartsWith($moduleTarget + [System.IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Generated artifact path escapes module target: $generatedPath"
            }
            if (Test-Path -LiteralPath $generatedPath) {
                New-Item -ItemType Directory -Force -Path $archiveTarget | Out-Null
                Move-Item -LiteralPath $generatedPath -Destination (Join-Path $archiveTarget $generatedName)
            }
        }
    }
    # javac's incremental cache does not always notice a project version change.
    # Refresh descriptor timestamps to regenerate module versions without deleting outputs.
    foreach ($module in $releaseModules) {
        $descriptor = Join-Path $releaseRoot "$module/src/main/java/module-info.java"
        if (Test-Path -LiteralPath $descriptor) {
            [System.IO.File]::SetLastWriteTimeUtc($descriptor, [DateTime]::UtcNow)
        }
    }
}
# Windows PowerShell represents native stderr (including JVM warnings) as error records.
# Maven's exit code and test reports determine failure.
try {
    $ErrorActionPreference = 'Continue'
    $maven = Join-Path $releaseRoot 'mvnw.cmd'
    if ($Stage -ne 'Validate') {
        $flattenPom = Join-Path $releaseRoot 'GuicedEE/services/Maven/flatten-maven-plugin/pom.xml'
        & $maven -B -ntp -f $flattenPom install '-DskipTests' '-Dmaven.javadoc.skip=true' '-Dcentral.publishing.skip=true' '-Dmaven.deploy.skip=true' 2>&1 |
            Tee-Object -FilePath (Join-Path $releaseOutput 'flatten-bootstrap.log')
        if ($LASTEXITCODE -ne 0) { throw "Flatten plugin bootstrap failed; see $releaseOutput" }
    }
    & $maven @releaseArgs 2>&1 | Tee-Object -FilePath (Join-Path $releaseOutput "$($Stage.ToLowerInvariant()).log")
    $releaseExitCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = 'Stop'
}
if ($releaseExitCode -ne 0) { throw "GuicedEE release $Stage failed; see $releaseOutput" }

if ($Stage -eq 'Package') {
    foreach ($module in $releaseModules) {
        [xml] $modulePom = Get-Content -LiteralPath (Join-Path $releaseRoot "$module/pom.xml") -Raw
        if ($modulePom.project.packaging -eq 'pom') { continue }
        $moduleVersion = [string]$modulePom.project.version
        if (-not $moduleVersion) { $moduleVersion = [string]$modulePom.project.parent.version }
        $artifactId = [string]$modulePom.project.artifactId
        $moduleJar = Join-Path $releaseRoot "$module/target/$artifactId-$moduleVersion.jar"
        if (-not (Test-Path -LiteralPath $moduleJar)) { throw "Missing release JAR: $moduleJar" }
        foreach ($classifier in @('sources', 'javadoc')) {
            $attachment = Join-Path $releaseRoot "$module/target/$artifactId-$moduleVersion-$classifier.jar"
            if (-not (Test-Path -LiteralPath $attachment)) { throw "Missing release attachment: $attachment" }
        }
        $description = & jar --describe-module --file $moduleJar
        if ($LASTEXITCODE -ne 0 -or -not ($description -match "@$([regex]::Escape($moduleVersion)) ")) {
            throw "Missing or stale JPMS descriptor: $moduleJar"
        }
    }
}

# Some existing modules configure testFailureIgnore directly in their POMs.
# Inspect fresh reports as well as Maven's exit status.
if ($Stage -eq 'Test') {
    foreach ($module in $releaseModules) {
        $reportDirectory = Join-Path $releaseRoot "$module/target/surefire-reports"
        if (-not (Test-Path -LiteralPath $reportDirectory)) { continue }
        foreach ($report in Get-ChildItem -LiteralPath $reportDirectory -Filter 'TEST-*.xml') {
            if ($report.LastWriteTime -lt $testStarted) { continue }
            [xml] $result = Get-Content -LiteralPath $report.FullName -Raw
            if ([int]$result.testsuite.failures -gt 0 -or [int]$result.testsuite.errors -gt 0) {
                throw "Release tests failed: $($report.FullName)"
            }
        }
    }
}
