/*
AstoCAD Installer Language File
Language: German
Author: Uwe Stöhr
*/

!insertmacro LANGFILE_EXT "German"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(Installiert für den aktuellen Benutzer)"

${LangFileString} TEXT_WELCOME "Dieser Assistent wird Sie durch die Installation von $(^NameDA) begleiten.$\r$\n\
				$\r$\n\
				$_CLICK"

${LangFileString} TEXT_FINISH_WEBSITE "Besuchen Sie AstoCAD.com für aktuelle Neuigkeiten"

${LangFileString} SecFileAssocTitle "Dateizuordnungen"
${LangFileString} SecDesktopTitle "Desktopsymbol"

${LangFileString} SecCoreDescription "Das Programm AstoCAD."
${LangFileString} SecFileAssocDescription "Vernüpfung zwischen AstoCAD und der .FCStd Dateiendung."
${LangFileString} SecDesktopDescription "Verknüpfung zu AstoCAD auf dem Desktop."

${LangFileString} AlreadyInstalled "AstoCAD ${APP_SERIES_KEY2} ist bereits installiert!$\r$\n\
				Wollen Sie AstoCAD dennoch über die bestehende Version installieren?"
${LangFileString} NewerInstalled "Sie versuchen eine Vesion von AstoCAD zu installieren, die älter als die derzeit installierte ist.$\r$\n\
				  Wenn Sie das wirklich wollen, müssen Sie erst das existierende AstoCAD $OldVersionNumber deinstallieren."

${LangFileString} FinishPageRun "AstoCAD starten"

${LangFileString} UnNotInRegistryLabel "Kann AstoCAD nicht in der Registry finden.$\r$\n\
					Desktopsymbole und Einträge im Startmenü können nicht entfernt werden."
${LangFileString} UnInstallRunning "Sie müssen AstoCAD zuerst beenden!"
${LangFileString} UnNotAdminLabel "Sie benötigen Administratorrechte um AstoCAD zu deinstallieren!"
${LangFileString} UnReallyRemoveLabel "Sind Sie sicher, dass sie AstoCAD und all seine Komponenten deinstallieren möchten?"
${LangFileString} UnAstoCADPreferencesTitle 'AstoCADs Benutzereinstellungen'

${LangFileString} SecUnPreferencesDescription 'Löscht AstoCADs Benutzereinstellungen$\r$\n\
						(Ordner $\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						für Sie oder für alle Benutzer (wenn Sie Admin sind).'
${LangFileString} DialogUnPreferences 'Sie haben ausgewählt, die AstoCAD-Benutzereinstellungen zu löschen.$\r$\n\
						Dies wird auch alle installierten AstoCAD-Addons löschen.$\r$\n\
						Sind Sie damit einverstanden?'
${LangFileString} SecUnProgramFilesDescription "Deinstalliert AstoCAD und all seine Komponenten."
