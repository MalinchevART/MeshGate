/* Издания: какво е ново и какво е поправено. Най-новото е първо; номерът му = apps/web/package.json. */
export type Release = { v: string; date: string; name: { bg: string; en: string }; items: { bg: string; en: string }[] }

export const RELEASES: Release[] = [
  {
    v: '0.1.2', date: '2026-12-27', name: { bg: 'Бета 1.2', en: 'Beta 1.2' },
    items: [
      { bg: 'Дървото на мрежата се отваря заключено и не се мести, докато не натиснеш катинара.', en: 'The network tree opens locked and stays still until you press the padlock.' },
      { bg: '„Настройка стъпка по стъпка“ напомня при всяко отваряне, докато остава базова стъпка, и пази журнал.', en: '“Setup step by step” reminds at every opening while a basic step remains, and keeps a journal.' },
      { bg: 'Сървърът може да има име, което се вижда до логото и на входа.', en: 'The server can have a name, shown next to the logo and at sign-in.' },
    ],
  },
  {
    v: '0.1.1', date: '2026-12-27', name: { bg: 'Бета 1.1', en: 'Beta 1.1' },
    items: [
      { bg: 'Преработени са Табло, Точки, Гейтове, Зони, Филтри, Правила за рутиране, Брокер, Мостове, „Време и полезност“ и Карта.', en: 'Reworked: Dashboard, Points, Gateways, Zones, Filters, Routing rules, Broker, Bridges, “Time and usefulness” and Map.' },
      { bg: 'Дърво на мрежата с всички нива; всеки гейт е закачен със собствена връзка.', en: 'Network tree with all levels; every gateway hangs on its own link.' },
      { bg: 'Филтрите по пътя на пакета: вход, ядро, изход.', en: 'Filters along the path of the packet: in, core, out.' },
      { bg: 'Топлинна карта от студено към топло, спрямо всички или всеки спрямо себе си.', en: 'Heat map from cold to warm, against all or each against itself.' },
      { bg: 'Телефон и голям екран: меню „☰“, цялата ширина, едри букви.', en: 'Phone and large screen: “☰” menu, full width, large text.' },
      { bg: 'Целият интерфейс и на английски, с текстовете от сървъра; езикът от екрана за вход важи и след влизането.', en: 'The whole interface in English too, server texts included; the language chosen at sign-in stays after it.' },
      { bg: 'Програми за Windows: инсталатор, копие на целия сървър за друг компютър и бекъп от разстояние. Ръководство на български.', en: 'Programs for Windows: an installer, a copy of the whole server for another computer and a remote backup. A manual in Bulgarian.' },
    ],
  },
  {
    v: '0.1.0', date: '2026-12-23', name: { bg: 'Бета за предаване', en: 'Hand-over beta' },
    items: [
      { bg: 'MQTT гейт със защитна стена: точки на връзка, осем нива на доверие, филтри в точка и посока, опознаване 48 часа.', en: 'MQTT gate with a firewall: connection points, eight trust levels, filters per point and direction, 48-hour learning.' },
      { bg: 'Мостове към външни брокери със защити.', en: 'Bridges to external brokers with guards.' },
      { bg: 'Наблюдение на мрежата: карта, възли, гейтове, пакети, измервания, критични събития и известия.', en: 'Network monitoring: map, nodes, gateways, packets, measurements, critical events and notifications.' },
      { bg: 'Нов раздел „Кой пречи“: кой рутер пречи, какво се губи, ако възел падне, подправен ли е възел, кой кого заглушава кой гейт не е съгласен с останалите, кой е спрял да праща навреме, кои възли говорят в хор, къде е спирал токът и кой излива интернет в ефира. При изпращане — съвет през кой гейт.', en: 'New section “Who gets in the way”: which router hurts the network, what is lost if a node goes down, whether a node is genuine, who drowns out whom, which gateway disagrees, who has stopped sending on time, which nodes talk in chorus, where the power was cut and who spills the internet onto the air. When sending: advice on which gateway to use.' },
      { bg: 'Таблата се отварят бързо и при голяма мрежа; сървърът вече не се претоварва от алармите.', en: 'Dashboards open fast on a large network; alarms no longer overload the server.' },
      { bg: 'Приемникът сам забелязва, когато брокерът не му дава пакети, и се свързва наново.', en: 'The receiver notices when the broker gives it no packets and reconnects by itself.' },
      { bg: 'Бекъп всяка нощ с проверка; възстановяването първо пази сегашната база и я връща при грешка.', en: 'Verified backup every night; restore first saves the current database and brings it back on failure.' },
      { bg: 'Правата на ролите важат навсякъде; токен спира заедно с акаунта на човека.', en: 'Role permissions apply everywhere; a token stops together with its owner.' },
    ],
  },
]
