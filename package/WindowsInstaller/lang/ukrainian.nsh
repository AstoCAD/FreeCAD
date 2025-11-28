/*
AstoCAD Installer Language File
Language: Ukrainian
*/

!insertmacro LANGFILE_EXT "Ukrainian"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(Встановлено для поточного користувача)"

${LangFileString} TEXT_WELCOME "За допомогою цього майстра ви зможете встановити $(^NameDA) у вашу систему.$\r$\n\
				$\r$\n\
				$_CLICK"

${LangFileString} TEXT_FINISH_WEBSITE "Відвідати AstoCAD.com, щоб ознайомитися з новинами, довідковими матеріалами та підказками"

${LangFileString} SecFileAssocTitle "Прив’язка файлів"
${LangFileString} SecDesktopTitle "Піктограма стільниці"

${LangFileString} SecCoreDescription "Файли AstoCAD."
${LangFileString} SecFileAssocDescription "Файли з суфіксом .FCStd автоматично відкриватимуться за допомогою AstoCAD."
${LangFileString} SecDesktopDescription "Піктограма AstoCAD на стільниці."

${LangFileString} AlreadyInstalled "AstoCAD ${APP_SERIES_KEY2} вже встановлено!$\r$\n\
				Чи хочете ви попри ці зауваження встановити AstoCAD на місце наявної версії?"
${LangFileString} NewerInstalled "Ви намагаєтеся встановити версію AstoCAD, яка є застарілою порівняно з вже встановленою.$\r$\n\
				  Якщо ви хочете встановити застарілу версію, вам слід спочатку вилучити вже встановлений AstoCAD $OldVersionNumber."

${LangFileString} FinishPageRun "Запустити AstoCAD"

${LangFileString} UnNotInRegistryLabel "Не вдалося знайти записи AstoCAD у регістрі.$\r$\n\
					Записи на стільниці і у меню запуску вилучено не буде."
${LangFileString} UnInstallRunning "Спочатку слід завершити роботу програми AstoCAD!"
${LangFileString} UnNotAdminLabel "Для вилучення AstoCAD вам слід мати привілеї адміністратора!"
${LangFileString} UnReallyRemoveLabel "Ви справді бажаєте повністю вилучити AstoCAD і всі його компоненти?"
${LangFileString} UnAstoCADPreferencesTitle 'Параметри AstoCAD, встановлені користувачем'

${LangFileString} SecUnPreferencesDescription 'Вилучає теку з налаштуваннями AstoCAD$\r$\n\
						$\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						для всіх користувачів.'
${LangFileString} SecUnProgramFilesDescription "Вилучити AstoCAD і всі його компоненти."
