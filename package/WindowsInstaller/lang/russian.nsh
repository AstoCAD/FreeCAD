/*
AstoCAD Installer Language File
Language: Russian
*/

!insertmacro LANGFILE_EXT "Russian"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(Установлено для текущего пользователя)"

${LangFileString} TEXT_WELCOME "Этот мастер проведет вас через процесс установки $(^NameDA). $\r$\n\
				$\r$\n\
				$_CLICK"

${LangFileString} TEXT_FINISH_WEBSITE "Перейти на AstoCAD.com за новостями, поддержкой и советами"

${LangFileString} SecFileAssocTitle "Ассоциации файлов"
${LangFileString} SecDesktopTitle "Значок на рабочем столе"

${LangFileString} SecCoreDescription "Файлы AstoCAD."
${LangFileString} SecFileAssocDescription "Файлы с расширением .FCStd будут автоматически открываться в AstoCAD."
${LangFileString} SecDesktopDescription "Значок AstoCAD на рабочем столе."

${LangFileString} AlreadyInstalled "AstoCAD ${APP_SERIES_KEY2} уже установлен!$\r$\n\
				Вы все равно хотите установить AstoCAD поверх существующей версии?"
${LangFileString} NewerInstalled "Вы пытаетесь установить более старую версию AstoCAD, чем уже установленная.$\r$\n\
				  Если вы действительно хотите этого, то сначала необходимо удалить существующий AstoCAD $OldVersionNumber."

${LangFileString} FinishPageRun "Запустить AstoCAD"

${LangFileString} UnNotInRegistryLabel "Не удалось найти AstoCAD в реестре.$\r$\n\
					Ярлыки на рабочем столе и в меню Пуск не будут удалены."
${LangFileString} UnInstallRunning "Вы должны сначала закрыть AstoCAD!"
${LangFileString} UnNotAdminLabel "Необходимо иметь права администратора для удаления AstoCAD!"
${LangFileString} UnReallyRemoveLabel "Вы действительно хотите полностью удалить AstoCAD и все его компоненты?"
${LangFileString} UnAstoCADPreferencesTitle 'Пользовательские настройки AstoCAD'

${LangFileString} SecUnPreferencesDescription 'Удалить настройки AstoCAD$\r$\n\
						(каталог $\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						для вас или для всех пользователей (если вы администратор).'
${LangFileString} SecUnProgramFilesDescription "Удалить AstoCAD и все его компоненты."
