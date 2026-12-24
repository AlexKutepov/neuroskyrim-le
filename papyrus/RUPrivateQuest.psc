Scriptname RUPrivateQuest extends Quest

; The SKSE event must have the same sender as the one-shot native quest alias.
; No idle polling. This script claims a single, named, two-adult thread.
Actor guest
sslThreadController owned
Bool stopping = False
Bool checking = False
Int emptyTicks = 0
Int pendingFee = 0

Event OnInit()
    RegisterForModEvent("RUPrivateInvite", "OnInvite")
EndEvent

Bool Function Ready(Actor person)
    If !person || person.IsChild() || person.IsDead() || person.IsDisabled() || person.IsUnconscious()
        Return False
    EndIf
    If person.IsInCombat() || person.IsBleedingOut() || person.IsSwimming() || person.IsOnMount()
        Return False
    EndIf
    If person.GetSleepState() != 0 || person.GetSitState() != 0 || person.GetCurrentScene() != None || person.IsWeaponDrawn()
        Return False
    EndIf
    Race currentRace = person.GetRace()
    If !currentRace
        Return False
    EndIf
    Int raceId = currentRace.GetFormID()
    Return raceId >= 0x13740 && raceId <= 0x13749
EndFunction

Bool Function Together(Actor playerRef, Actor partner)
    If stopping || !Ready(playerRef) || !Ready(partner) || playerRef == partner
        Return False
    EndIf
    If partner.IsHostileToActor(playerRef) || !Game.IsMovementControlsEnabled() || Utility.IsInMenuMode()
        Return False
    EndIf
    Return partner.GetDistance(playerRef) <= 400.0
EndFunction

Function ReleasePair()
    UnregisterForUpdate()
    UnregisterForKey(49)
    ReferenceAlias pending = GetAlias(0) as ReferenceAlias
    ReferenceAlias active = GetAlias(1) as ReferenceAlias
    If guest && pending.GetReference() == guest
        pending.Clear()
    EndIf
    If guest && active.GetReference() == guest
        active.Clear()
    EndIf
    emptyTicks = 0
    pendingFee = 0
    owned = None
    guest = None
    stopping = False
    checking = False
EndFunction

Bool Function IsOurs()
    Return owned && guest && owned.HasActor(guest) && owned.HasActor(Game.GetPlayer()) && owned.GetHook() == "RUPrivate"
EndFunction

Function OnInvite(String ev, String arg, Float number, Form sender)
    Actor person = sender as Actor
    ReferenceAlias pending = GetAlias(0) as ReferenceAlias
    ReferenceAlias active = GetAlias(1) as ReferenceAlias
    If ev != "RUPrivateInvite" || !person || !pending || !active || checking || guest
        Return
    EndIf
    If pending.GetReference() != person || active.GetReference() != None
        Return
    EndIf
    If arg == "RUVisit"
        If number < 1.0 || number > 9999.0 || (number as Int) != number
            Return
        EndIf
    ElseIf arg != "RUCompany" || number != 0.0
        Return
    EndIf
    checking = True
    stopping = False
    guest = person
    RegisterForKey(49)
    Actor playerRef = Game.GetPlayer()
    SexLabFramework api = SexLabUtil.GetAPI()
    If !api || !api.Enabled || api.GetVersion() != 16101
        Debug.Notification("SexLab: MCM > Install/Update")
        ReleasePair()
        Return
    EndIf
    If !Together(playerRef,person) || api.IsActorActive(person) || api.IsActorActive(playerRef)
        Debug.Notification("SexLab: busy")
        ReleasePair()
        Return
    EndIf
    If !api.IsValidActor(person) || !api.IsValidActor(playerRef)
        Debug.Notification("SexLab: unavailable")
        ReleasePair()
        Return
    EndIf
    Actor[] pair = new Actor[2]
    pair[0] = playerRef
    pair[1] = person
    pair = api.SortActors(pair, True)
    sslBaseAnimation[] choices = api.PickAnimationsByActors(pair, 64, False)
    If choices && choices.Length > 0
        choices = api.RemoveTagged(choices, "Aggressive")
    EndIf
    If !choices || choices.Length == 0
        Debug.Notification("SexLab: no matching animations")
        ReleasePair()
        Return
    EndIf
    If !Together(playerRef,person) || !api.Enabled || pending.GetReference() != person || stopping
        ReleasePair()
        Return
    EndIf
    If number > 0.0 && playerRef.GetItemCount(Game.GetForm(15)) < (number as Int)
        Debug.Notification("RU: not enough gold")
        ReleasePair()
        Return
    EndIf
    active.ForceRefTo(person)
    If active.GetReference() != person || pending.GetReference() != person || stopping
        ReleasePair()
        Return
    EndIf
    pending.Clear()
    Int tid = api.StartSex(pair, choices, None, None, False, "RUPrivate")
    If tid < 0
        Debug.Notification("SexLab: start failed")
        ReleasePair()
        Return
    EndIf
    pendingFee = number as Int
    owned = api.GetController(tid)
    checking = False
    Debug.Trace("RUPrivate: thread accepted " + tid)
    If stopping && IsOurs()
        owned.EndAnimation(True)
    EndIf
    RegisterForSingleUpdate(1.0)
EndFunction

Event OnKeyDown(Int keyCode)
    If keyCode == 49 && guest && !Utility.IsInMenuMode()
        stopping = True
        If !checking && IsOurs()
            owned.EndAnimation(True)
        EndIf
    EndIf
EndEvent

Event OnUpdate()
    If !guest
        Return
    EndIf
    If IsOurs()
        emptyTicks = 0
        If stopping || guest.IsInCombat() || Game.GetPlayer().IsInCombat()
            owned.EndAnimation(True)
        ElseIf pendingFee > 0
            Int due = pendingFee
            pendingFee = 0
            Actor payer = Game.GetPlayer()
            Form coin = Game.GetForm(15)
            Int before = payer.GetItemCount(coin)
            Int held = guest.GetItemCount(coin)
            If !IsOurs() || stopping || before < due || due > 9999 || guest.IsDead() || guest.IsChild() || payer.IsChild()
                stopping = True
            Else
                payer.RemoveItem(coin, due, True, guest)
                If payer.GetItemCount(coin) == before - due && guest.GetItemCount(coin) == held + due
                    Debug.Notification("RU: -" + due + " gold")
                Else
                    stopping = True
                    Debug.Notification("RU: check gold")
                EndIf
            EndIf
            If stopping && IsOurs()
                owned.EndAnimation(True)
            EndIf
        EndIf
    Else
        emptyTicks += 1
        If emptyTicks >= 3
            ReleasePair()
            Return
        EndIf
    EndIf
    RegisterForSingleUpdate(1.0)
EndEvent
