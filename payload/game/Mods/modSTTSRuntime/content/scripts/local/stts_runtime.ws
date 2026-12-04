// S+TTS Reader: the only TW3SE-native boundary. No Flash/search/audio changes.
// Missing/incompatible imports can fail game compilation BEFORE a runtime probe.
import function TW3SE_SetVar(key : string, value : string) : bool;
import function TW3SE_GetVar(key : string) : string;
import function TW3SE_Emit(text : string);

function W3TTSBridgeReadState() : string
{
    return TW3SE_GetVar("w3tts.player.v1");
}

function W3TTSBridgeWriteState(payload : string) : bool
{
    return TW3SE_SetVar("w3tts.player.v1", payload);
}

function W3TTSBridgeDiagnostic(text : string)
{
    TW3SE_Emit(text);
}

exec function w3tts_player_state(payload : string)
{
    if (!W3TTSBridgeWriteState(payload))
    {
        W3TTSBridgeDiagnostic("W3TTS_PLAYER_STORE_FAILED");
    }
}

exec function w3tts_bridge_probe(nonce : string)
{
    var stored : bool;
    var value : string;
    // One fixed own key; no gameplay mutations, accumulating keys or state reset.
    if (StrLen(nonce) != 32) return;
    stored = TW3SE_SetVar("w3tts.bridge.probe", nonce);
    value = TW3SE_GetVar("w3tts.bridge.probe");
    if (!stored || value != nonce)
    {
        TW3SE_Emit("W3TTS_BRIDGE_ERROR|" + nonce);
        return;
    }
    TW3SE_Emit("W3TTS_BRIDGE_OK|" + nonce);
}

function W3TTSLogPopupItem(item : SItemUniqueId)
{
    Log("W3TTS_REOPEN_ITEM|" + TW3SE_GetVar("w3tts.book.world") + "|" + ItemToFlashUInt(item));
}

exec function w3tts_book_world(world : int)
{
    if (world > 0)
        TW3SE_SetVar("w3tts.book.world", IntToString(world));
}

exec function w3tts_book_request()
{
    // Reject an open request before queuing it if the key belongs to an open menu.
    if (!thePlayer || !theGame.GetGuiManager() || theGame.GetGuiManager().IsAnyMenu()
        || theGame.IsBlackscreenOrFading() || theGame.IsDialogOrCutscenePlaying())
        return;
    Log("W3TTS_REOPEN_REQUEST|" + TW3SE_GetVar("w3tts.book.world"));
}

exec function w3tts_book_open(world : int, preferred : int)
{
    var inventory : CInventoryComponent;
    var items : array<SItemUniqueId>;
    var item, firstUnread, wanted : SItemUniqueId;
    var popup : BookPopupFeedback;
    var category : name;
    var i : int;

    if (world <= 0 || TW3SE_GetVar("w3tts.book.world") != IntToString(world))
        return;
    if (!thePlayer || thePlayer.IsCiri() || !theGame.GetGuiManager()
        || theGame.GetGuiManager().IsAnyMenu() || theGame.IsBlackscreenOrFading()
        || theGame.IsDialogOrCutscenePlaying())
        return;
    inventory = thePlayer.inv;
    if (!inventory) return;
    firstUnread = GetInvalidUniqueId();
    wanted = GetInvalidUniqueId();
    inventory.GetAllItems(items);
    for (i = 0; i < items.Size(); i += 1)
    {
        item = items[i];
        if (!inventory.IsIdValid(item) || !inventory.ItemHasTag(item, 'ReadableItem')
            || inventory.ItemHasTag(item, 'NoShow') || inventory.ItemHasTag(item, 'Painting'))
            continue;
        category = inventory.GetItemCategory(item);
        if (category == 'crafting_schematic' || category == 'alchemy_recipe')
            continue;
        if (preferred != 0 && ItemToFlashUInt(item) == preferred)
        {
            wanted = item;
            break;
        }
        if (!inventory.IsIdValid(firstUnread) && !inventory.IsBookRead(item))
            firstUnread = item;
    }
    if (!inventory.IsIdValid(wanted)) wanted = firstUnread;
    if (!inventory.IsIdValid(wanted)) return;

    popup = new BookPopupFeedback in thePlayer;
    popup.SetMessageTitle(GetLocStringByKeyExt(inventory.GetItemLocalizedNameByUniqueID(wanted)));
    popup.SetMessageText(inventory.GetBookText(wanted));
    popup.curInventory = inventory;
    popup.bookItemId = wanted;
    popup.singleBookMode = false;
    popup.PauseGame = true;
    theGame.RequestMenu('PopupMenu', popup);
}

function W3TTSBridgeReadLogStatus() : string
{
    return TW3SE_GetVar("w3tts.log.status");
}

function W3TTSBridgeReadLogEpoch() : string
{
    return TW3SE_GetVar("w3tts.log.epoch");
}

exec function w3tts_game_log(status : string, epoch : string)
{
    if (status != "missing" && status != "inaccessible" && status != "waiting" &&
        status != "ready" && status != "model_starting" && status != "model_error")
    {
        return;
    }
    if (epoch != "0" && StrLen(epoch) != 16)
    {
        return;
    }
    TW3SE_SetVar("w3tts.log.status", status);
    TW3SE_SetVar("w3tts.log.epoch", epoch);
}
