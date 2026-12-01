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
