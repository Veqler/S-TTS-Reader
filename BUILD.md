# Build and review S+TTS Reader v1.1.1 on Windows

Use Windows x64, CPython 3.12.2, a locally installed copy of The Witcher 3 5.02 and matching REDkit data, Java 17 and FFDec 26.4.0. Use a short path for the output and an empty build folder outside the game installation. You can build against any one of the four [verified release ZIPs](https://github.com/Veqler/S-TTS-Reader/releases/tag/v1.1.1). That ZIP supplies the matching portable runtime, model assets, license notices and the exact search icon. The source checkout contains each edition's configuration.

Set `$releaseZip`, `$game`, `$redkit`, `$java`, `$ffdec` and `$scratch` to the absolute paths for your ZIP, game, REDkit, Java executable, FFDec JAR and an empty working directory. Run the following in PowerShell from the repository root.

Check out `v1.1.1` for the four ZIPs attached to this release. For Italian and Polish, set `$env:STTS_SOURCE_EDITION = 'IT-PL'` in the build shell and use the exact IT/PL release ZIP. Leave that environment variable unset for EN/RU, FR/ES/DE and CN.

## Verify and reconstruct sources

```powershell
$depot = Join-Path $redkit 'r4data'
$exports = Join-Path $scratch 'baseline-ui'
$build = Join-Path $scratch 'build'
$patchFolder = if ($env:STTS_SOURCE_EDITION -eq "IT-PL") { "editions/IT-PL/patches/actionscript" } else { "patches/actionscript" }
$cases = Get-ChildItem "$patchFolder/*.json" | ForEach-Object {
    Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json
}
python -B tools/review_sources.py verify $releaseZip
if ($LASTEXITCODE) { throw 'Release verification failed' }

$baselines = $cases | Sort-Object base_export -Unique
foreach ($case in $baselines) {
    $baseScreen = $case.base_export.Split('/')[1]
    $base = $cases | Where-Object { $_.screen -eq $baseScreen -and $_.class -eq $case.class }
    $baseSwf = Join-Path $depot ([IO.Path]::ChangeExtension($base.resource, '.swf'))
    & $java -jar $ffdec -cli -selectclass $base.class -export script (Join-Path $exports $baseScreen) $baseSwf
    if ($LASTEXITCODE) { throw "FFDec export failed for $baseScreen" }
}
python -B tools/review_sources.py materialize --release $releaseZip --game $game --exports $exports --output $build
if ($LASTEXITCODE) { throw 'Source reconstruction failed' }
```

Tutorial and Crafting take the original Alchemy `DropdownListModuleBase` as their source baseline. Their own original movies are the compilation inputs. The Inventory replaces `ContextInfoManager` before `InventoryTabbedListModule` in the same movie.

## Rebuild the Flash interfaces

```powershell
$wcc = Join-Path $redkit 'bin/x64_RedKit/wcc_lite.exe'
$workspace = Join-Path $scratch 'cook-workspace'
New-Item -ItemType Directory -Path $workspace | Out-Null
foreach ($group in ($cases | Group-Object screen)) {
    $panel = Join-Path $scratch $group.Name
    New-Item -ItemType Directory -Path $panel | Out-Null
    $patches = @($group.Group | Sort-Object compile_order)
    $resource = $patches[0].resource
    $original = Join-Path $depot $resource
    $movie = [IO.Path]::ChangeExtension($original, '.swf')
    foreach ($patch in $patches) {
        $compiled = Join-Path $panel ("panel-" + $patch.compile_order + ".swf")
        $source = Join-Path $build $patch.output
        & $java -jar $ffdec -cli -replace $movie $compiled $patch.class $source
        if ($LASTEXITCODE -or !(Test-Path -LiteralPath $compiled)) {
            throw "FFDec replacement failed for $($patch.class)"
        }
        $movie = $compiled
    }

    if ($patches.fix_scaleform_extensions -contains $true) {
        $fixed = Join-Path $panel 'panel-scaleform-fixed.swf'
        python -B tools/fix_scaleform_extensions.py $movie $fixed
        if ($LASTEXITCODE) { throw "Scaleform namespace fix failed for $($group.Name)" }
        $movie = $fixed
    }

    $panelDepot = Join-Path $panel 'depot'
    $redswf = Join-Path $panelDepot $resource
    python -B tools/build_redswf.py --original $original --swf $movie --output $redswf
    if ($LASTEXITCODE) { throw "REDSWF wrapping failed for $($group.Name)" }

    $bundle = Join-Path (Join-Path $build 'payload') $patches[0].release_bundle
    $content = Split-Path $bundle -Parent
    New-Item -ItemType Directory -Path $content -Force | Out-Null
    Push-Location (Split-Path $wcc -Parent)
    try {
        & $wcc pack -agreetoterms -uncookDir "$depot\" -workspaceDir "$workspace\" "-dir=$panelDepot\" "-outdir=$content\"
        if ($LASTEXITCODE) { throw "REDkit pack failed for $($group.Name)" }
        & $wcc metadatastore -agreetoterms -uncookDir "$depot\" -workspaceDir "$workspace\" "-path=$content\"
        if ($LASTEXITCODE) { throw "REDkit metadatastore failed for $($group.Name)" }
    } finally { Pop-Location }

    $metadata = Join-Path $content 'metadata.store'
    python -B tools/review_sources.py check-bundle --resource $resource --bundle $bundle --metadata $metadata --redswf $redswf
    if ($LASTEXITCODE) { throw "Bundle verification failed for $($group.Name)" }
}
```

Run REDkit operations sequentially. If the cooker remains open after reporting completion, verify the expected output before closing that cooker instance. Rebuilding the movies or cooker metadata may change their binary hashes. The verification command checks the exact distributed archive, and the bundle command checks each rebuilt asset against its metadata.

## Stage a local installer

```powershell
$stage = Join-Path $scratch 'staged'
python -B tools/review_sources.py stage --release $releaseZip --build $build --output $stage
if ($LASTEXITCODE) { throw 'Installer staging failed' }
```

Staging overlays the reconstructed files on the selected release and updates the installer checksums. Install TW3SE 1.4.3 separately, then follow that edition's instructions from [the README](README.md#downloads). Use an isolated game installation and profile when testing a rebuild. The game compiles WitcherScript when it starts.
