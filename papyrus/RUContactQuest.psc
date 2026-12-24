Scriptname RUContactQuest extends Quest

Event OnInit()
    RegisterForModEvent("RUConfirmedGift", "OnGift")
    RegisterForModEvent("RUPlayerGaze", "OnGaze")
EndEvent

Function OnGaze(String ev, String arg, Float on, Form sender)
    Actor who = sender as Actor
    If !who || who == Game.GetPlayer() || who.IsDead() || who.GetCurrentScene() != None
        Return
    EndIf
    If on < 0.5
        who.ClearLookAt()
    ElseIf who.GetDistance(Game.GetPlayer()) <= 500.0 && !who.IsInCombat() && !who.IsUnconscious() && who.GetSleepState() == 0
        who.SetLookAt(Game.GetPlayer(), False)
    EndIf
EndFunction

; Alias 0 is filled by the native Y handler. This event spends no items from text.
; A single vanilla transfer preserves item data. Neither retries nor AddItem are used.
Bool serving = False
Function OnGift(String ev, String arg, Float number, Form sender)
    Actor who = sender as Actor
    Actor me = Game.GetPlayer()
    ReferenceAlias pending = GetAlias(0) as ReferenceAlias
    ReferenceAlias receipt = GetAlias(1) as ReferenceAlias
    If serving || !who || who == me || ev != "RUConfirmedGift" || !pending || !receipt
        Return
    EndIf
    If pending.GetReference() != who || receipt.GetReference() != None
        Return
    EndIf
    serving = True
    Int amount = number as Int
    Actor giver = me
    Actor receiver = who
    If amount < 0
        amount = -amount
        giver = who
        receiver = me
    EndIf
    Form item = Game.GetForm(arg as Int)
    If item && amount > 0 && amount <= 99999 && !who.IsDead() && !me.IsDead() && !who.IsInCombat() && !me.IsInCombat() && who.GetCurrentScene() == None && who.GetDistance(me) <= 650.0
        Int owned = giver.GetItemCount(item)
        Int held = receiver.GetItemCount(item)
        If owned >= amount && held >= 0 && pending.GetReference() == who
            giver.RemoveItem(item, amount, True, receiver)
            Int attempts = 0
            While attempts < 12 && pending.GetReference() == who
                If giver.GetItemCount(item) == owned - amount && receiver.GetItemCount(item) == held + amount
                    receipt.ForceRefTo(who)
                    attempts = 12
                Else
                    Utility.Wait(0.10)
                    attempts += 1
                EndIf
            EndWhile
        EndIf
    EndIf
    If pending.GetReference() == who
        pending.Clear()
    EndIf
    serving = False
EndFunction
