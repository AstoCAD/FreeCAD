/*
AstoCAD Installer Language File
Language: Norwegian
*/

!insertmacro LANGFILE_EXT "Norwegian"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(Installer for denne brukeren)"

${LangFileString} TEXT_WELCOME "Denne veiviseren installerer $(^NameDA) på datamaskinen din.$\r$\n\
				$\r$\n\
				$_CLICK"

${LangFileString} TEXT_FINISH_WEBSITE "Besøk AstoCAD.com for de seneste nyhetene, hjelp og støtte"

${LangFileString} SecFileAssocTitle "Fil-assosiasjoner"
${LangFileString} SecDesktopTitle "Skrivebordsikon"

${LangFileString} SecCoreDescription "AstoCAD-filene."
${LangFileString} SecFileAssocDescription "Filer med endelsen .FCStd åpnes automatisk i AstoCAD."
${LangFileString} SecDesktopDescription "Et AstoCAD-ikon på skrivebordet."

${LangFileString} AlreadyInstalled "AstoCAD ${APP_SERIES_KEY2} er allerede installert!$\r$\n\
				Vil du likevel installere AstoCAD over den eksisterende versjonen?"
${LangFileString} NewerInstalled "Du prøver å installere en eldre versjon av AstoCAD enn den du har installert fra før.$\r$\n\
				  Dersom du ønsker dette må du avinstallere AstoCAD $OldVersionNumber først."

${LangFileString} FinishPageRun "Start AstoCAD"

${LangFileString} UnNotInRegistryLabel "Fant ikke AstoCAD i registeret.$\r$\n\
					Snarveier på skrivebordet og i startmenyen fjernes ikke."
${LangFileString} UnInstallRunning "Du må avslutte AstoCAD først!"
${LangFileString} UnNotAdminLabel "Du må ha administratorrettigheter for å fjerne AstoCAD!"
${LangFileString} UnReallyRemoveLabel "Er du sikker på at du vil fjerne AstoCAD og alle tilhørende komponenter?"
${LangFileString} UnAstoCADPreferencesTitle 'AstoCAD sine bruker innstillinger'

${LangFileString} SecUnPreferencesDescription 'Sletter AstoCAD sine konfigurasjonsmapper$\r$\n\
						$\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						for alle brukere.'
${LangFileString} SecUnProgramFilesDescription "Avinstallerer AstoCAD og alle delkomponenter."
