# Build and run beta 4.1 on Windows

## Inputs

Use Windows x64, CPython 3.12.2, a legally obtained matching The Witcher 3 installation and REDkit data, Eclipse Temurin Java 17 and FFDec 26.4.0. Use the original release ZIP from the [release record](README.md) to verify inputs and recover the exact search icon, portable runtime, and distribution notices. The build tool rejects the wrong archive or a script baseline whose normalized text differs. The archive is also required for the local installer staging command below.

Use short absolute paths. In the following PowerShell commands, set `$releaseZip`, `$game`, `$redkit`, `$java`, and `$ffdec` to the ZIP, game installation, REDkit installation, Java executable and FFDec JAR, respectively. Create a separate empty build parent and set `$scratch` to its absolute path. Run the commands from the repository root. Start each build step only after the previous one succeeds.

## Reconstruct the sources

```powershell
$depot = Join-Path $redkit 'r4data'
$exports = Join-Path $scratch 'baseline-ui'
$build = Join-Path $scratch 'build'
python -B tools/review_sources.py verify $releaseZip
if ($LASTEXITCODE) { throw 'Reference verification failed' }

$cases = Get-ChildItem patches/actionscript/*.json | ForEach-Object {
    [PSCustomObject]@{ Screen = $_.BaseName; Data = (Get-Content $_ -Raw | ConvertFrom-Json) }
}
foreach ($case in $cases) {
    $ui = $case.Data
    if ($case.Screen -in @('tutorials', 'crafting')) { continue }
    $baseSwf = Join-Path $depot ([IO.Path]::ChangeExtension($ui.resource, '.swf'))
    & $java -jar $ffdec -cli -selectclass $ui.class -export script (Join-Path $exports $case.Screen) $baseSwf
    if ($LASTEXITCODE) { throw "FFDec export failed for $($case.Screen)" }
}
python -B tools/review_sources.py materialize --release $releaseZip --game $game --exports $exports --output $build
if ($LASTEXITCODE) { throw 'Source reconstruction failed' }
```

Tutorials and Crafting use the clean Alchemy export of the common `DropdownListModuleBase` as the **source text baseline**. Their own original SWFs are the **compiler** inputs below. Each patch lists its class, resource, source hashes and release-bundle reference.

## Compile and package each UI override

```powershell
$wcc = Join-Path $redkit 'bin/x64_RedKit/wcc_lite.exe'
$workspace = Join-Path $scratch 'cook-workspace'
New-Item -ItemType Directory -Path $workspace | Out-Null
foreach ($case in $cases) {
    $ui = $case.Data
    $panel = Join-Path $scratch $case.Screen
    New-Item -ItemType Directory -Path $panel | Out-Null
    $original = Join-Path $depot $ui.resource
    $baseSwf = [IO.Path]::ChangeExtension($original, '.swf')
    $swf = Join-Path $panel 'patched.swf'
    $source = Join-Path $build $ui.output
    & $java -jar $ffdec -cli -replace $baseSwf $swf $ui.class $source
    if ($LASTEXITCODE) { throw "FFDec replacement failed for $($case.Screen)" }

    $panelDepot = Join-Path $panel 'depot'
    $redswf = Join-Path $panelDepot $ui.resource
    python -B tools/build_redswf.py --original $original --swf $swf --output $redswf
    if ($LASTEXITCODE) { throw "REDSWF wrapping failed for $($case.Screen)" }

    $bundle = Join-Path (Join-Path $build 'payload') $ui.release_bundle
    $content = Split-Path $bundle -Parent
    $metadata = Join-Path $content 'metadata.store'
    Push-Location (Split-Path $wcc -Parent)
    try {
        & $wcc pack -agreetoterms -uncookDir "$depot\" -workspaceDir "$workspace\" "-dir=$panelDepot\" "-outdir=$content\"
        if ($LASTEXITCODE) { throw "REDkit pack failed for $($case.Screen)" }
        & $wcc metadatastore -agreetoterms -uncookDir "$depot\" -workspaceDir "$workspace\" "-path=$content\"
        if ($LASTEXITCODE) { throw "REDkit metadatastore failed for $($case.Screen)" }
    } finally { Pop-Location }

    python -B tools/review_sources.py check-bundle --resource $ui.resource --bundle $bundle --metadata $metadata --redswf $redswf
    if ($LASTEXITCODE) { throw "Bundle verification failed for $($case.Screen)" }
}
```

Run the REDkit commands sequentially. If the cooker stays open after reporting completion, verify the expected bundle or metadata output before closing that cooker instance and moving on. For Tutorial, Crafting and Inventory, export the root class before and after the child-class replacement with FFDec `-format script:pcode -selectclass <qualified-root-class> -export script <output> <swf>` and compare the two P-code files. The root classes are `red.game.witcher3.menus.glossary.GlossaryTutorialsMenu`, `red.game.witcher3.menus.crafting.CraftingMenu`, and `red.game.witcher3.menus.inventory_menu.MenuInventory` respectively. Keep their P-code unchanged. Cooker metadata and compilation can yield different binary hashes from the reference release even with identical reconstructed source inputs.

## Stage the installer and run

Stage into a new directory. This step uses the original release ZIP to supply the pinned third-party runtime and its accompanying notices. It overlays the reconstructed game files and recalculates both installer inventories.

```powershell
$stage = Join-Path $scratch 'staged'
python -B tools/review_sources.py stage --release $releaseZip --build $build --output $stage
if ($LASTEXITCODE) { throw 'Installer staging failed' }
```

The staged folder is for local review. Use the unchanged reference ZIP for moderation of the original uploaded package. See [Third-party dependencies](THIRD_PARTY.md) for individual upstream sources and versions if checking the bundled runtime.

To test the installer, use a separate game installation and Windows profile. Install TW3SE 1.3.1 separately for the documented 5.01 DX12 setup. Enable its native API and Lua support for autostart as described by its author. With the game closed, run `INSTALL.cmd` from the complete package, then start the game normally. The installed `START_READER.cmd` provides a manual fallback. Close the game before running `UNINSTALL.cmd`.

No C or C++ build is required. The installer and the Python/Lua code run as supplied, and the game compiles WitcherScript when it starts.

## Inspect runtime dependencies separately

For a standalone dependency inspection, install the x64 CPython 3.12.2 release and set `$pythonBase` to that installation. In a separate environment, install the pinned wheels and stage a portable inspection copy.

```powershell
$venv = Join-Path $scratch 'venv'
python -m venv $venv
& (Join-Path $venv 'Scripts/python.exe') -m pip install --only-binary=:all: -r dependencies/requirements-runtime.txt
if ($LASTEXITCODE) { throw 'Python dependency installation failed' }
python -B tools/stage_portable_python.py --base $pythonBase --venv $venv --output (Join-Path $scratch 'runtime')
```

The versions and sources are pinned for inspection. Upstream wheels, model URLs and the moving FFmpeg download can change. Use the reference archive for byte-exact inputs and apply the hashes before running binaries or loading serialized models. An independently installed dependency tree may differ in file inventory and is separate from the verified release staging process.
