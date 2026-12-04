// Used only by the isolated inventory search candidate.
class W3TTSSearchInventory extends W3GuiPlayerInventoryComponent
{
    public function SetInventoryFlashObjectForItem(itemId : SItemUniqueId, out flashObject : CScriptedFlashObject) : void
    {
        super.SetInventoryFlashObjectForItem(itemId, flashObject);
        flashObject.SetMemberFlashString("description", W3TTSGetSearchDescription(itemId));
        flashObject.SetMemberFlashString("itemName", GetLocStringByKeyExt(_inv.GetItemLocalizedNameByUniqueID(itemId)));
    }
    private var w3DescriptionEnabled : bool;
    private var w3DescriptionProvider : W3TooltipComponent;

    public function W3TTSSetDescriptionProvider(provider : W3TooltipComponent, enabled : bool) : void
    {
        w3DescriptionProvider = provider;
        w3DescriptionEnabled = enabled;
    }

    private function W3TTSTooltipArrayText(data : CScriptedFlashObject, fieldName : string) : string
    {
        var rows : CScriptedFlashArray;
        var row : CScriptedFlashObject;
        var i : int;
        var text : string;
        rows = data.GetMemberFlashArray(fieldName);
        if (!rows) return "";
        for (i = 0; i < rows.GetLength(); i += 1)
        {
            row = rows.GetElementFlashObject(i);
            if (row)
                text += "<br>" + row.GetMemberFlashString("name") + " " + row.GetMemberFlashString("label") + " " + row.GetMemberFlashString("value");
        }
        return text;
    }

    private function W3TTSGetSearchDescription(itemId : SItemUniqueId) : string
    {
        var data : CScriptedFlashObject;
        var text : string;
        // The native item description accompanies the row even before the checkbox is toggled.
        text = GetLocStringByKeyExt(_inv.GetItemLocalizedDescriptionByUniqueID(itemId));
        if (!w3DescriptionEnabled || !w3DescriptionProvider) return text;
        data = w3DescriptionProvider.GetBaseItemData(itemId, _inv);
        if (!data) return text;
        text += "<br>" + data.GetMemberFlashString("Description") + "<br>" + data.GetMemberFlashString("ItemRarity") + "<br>" + data.GetMemberFlashString("PrimaryStatLabel") + "<br>" + data.GetMemberFlashString("appliedEnchantmentInfo") + "<br>" + data.GetMemberFlashString("TransmogText");
        text += W3TTSTooltipArrayText(data, "StatsList");
        text += W3TTSTooltipArrayText(data, "PropertiesList");
        text += W3TTSTooltipArrayText(data, "SocketsList");
        text += W3TTSTooltipArrayText(data, "SetStatsList");
        if (_inv.ItemHasTag(itemId, 'ReadableItem') && _inv.IsBookRead(itemId))
            text += "<br>" + _inv.GetBookTextByName(_inv.GetItemName(itemId));
        return text;
    }
}
