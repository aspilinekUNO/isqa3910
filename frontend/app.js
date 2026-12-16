document.addEventListener('DOMContentLoaded', async () => {
  const topicDropdown = document.querySelector('.topic-dropdown');
  const topicSummary = document.getElementById('topic-selected');
  const topicItems = document.querySelectorAll('.topic-dropdown .menu-item');
  const topicValue = () => document.querySelector('.topic-dropdown .menu-item.active')?.dataset.topic || 'General';
  const schoolDropdown = document.querySelector('.school-dropdown');
  const schoolSummary = document.getElementById('school-selected');
  const schoolMenu = document.getElementById('school-menu');
  const questionForm = document.getElementById('question-form');
  const questionInput = document.querySelector('.composer input');
  const resetFiltersButton = document.getElementById('reset-filters');
  const visitSchoolButton = document.getElementById('visit-school-site');
  const chatWindow = document.getElementById('chat-window');
  const newChatButton = document.getElementById('new-chat');
  const chatHistory = document.getElementById('chat-history');
  const chatHistoryStatus = document.getElementById('chat-history-status');
  const bookmarksContainer = document.getElementById('bookmarks');
  const bookmarksStatus = document.getElementById('bookmarks-status');
  const informationTreeContainer = document.getElementById('information-tree');
  const defaultSchoolName = 'District';
  let schoolOptions = [];
  let informationTreeData = null;
  const loginScreen = document.getElementById('login-screen');
  const application = document.getElementById('application');
  const loginButton = document.getElementById('login-button');
  const adminDashboardButton = document.getElementById('admin-dashboard-button');
  const currentUser = document.getElementById('current-user');
  const profileDetails = document.getElementById('profile-details');
  const sendButton = questionForm?.querySelector('button[type="submit"]');
  let authVersion = 0;
  let currentUserId = null;
  let currentConversationId = null;
  let conversations = [];
  let bookmarks = [];
  let bookmarksLoaded = false;
  let bookmarkBusy = false;
  let chatControlsEnabled = false;

  const setComposerEnabled = (enabled) => {
    if (questionInput) questionInput.disabled = !enabled;
    if (sendButton) sendButton.disabled = !enabled;
    chatControlsEnabled = enabled;
    newChatButton.disabled = !enabled;
    chatHistory.querySelectorAll('button').forEach((button) => { button.disabled = !enabled; });
  };
  setComposerEnabled(false);

  const getSchoolItems = () => document.querySelectorAll('.school-dropdown .menu-item');

  const createTimeStamp = (timestamp) => {
    const now = timestamp ? new Date(timestamp) : new Date();
    return now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  };

  const getSelectedSchool = () => {
    const activeItem = document.querySelector('.school-dropdown .menu-item.active');
    return activeItem ? activeItem.dataset.school : defaultSchoolName;
  };

  const getSelectedSchoolUrl = () => {
    const selectedSchool = getSelectedSchool();
    const school = schoolOptions.find((option) => option.name === selectedSchool);
    return school ? school.url : '';
  };

  const renderSchoolMenu = (schools) => {
    if (!schoolMenu) {
      return;
    }

    schoolMenu.innerHTML = '';

    schools.forEach((school) => {
      const menuItem = document.createElement('button');
      menuItem.type = 'button';
      menuItem.className = 'menu-item';
      menuItem.dataset.school = school.name;
      menuItem.dataset.url = school.url;
      menuItem.textContent = school.name;

      if (school.name === defaultSchoolName) {
        menuItem.classList.add('active');
      }

      menuItem.addEventListener('click', () => {
        getSchoolItems().forEach((item) => item.classList.toggle('active', item === menuItem));
        syncSchoolSummary();
        if (schoolDropdown) {
          schoolDropdown.removeAttribute('open');
        }
      });

      schoolMenu.appendChild(menuItem);
    });
  };

  const loadSchoolOptions = async () => {
    try {
      const response = await fetch('/api/schools');
      if (!response.ok) {
        throw new Error(`School list request failed with status ${response.status}`);
      }
      schoolOptions = await response.json();
    } catch (error) {
      console.error('Unable to load school list from CSV:', error);
      schoolOptions = [];
    }

    if (!schoolOptions.length) {
      schoolOptions = [{ name: defaultSchoolName, url: 'https://www.mpsomaha.org/' }];
    }

    renderSchoolMenu(schoolOptions);
    syncSchoolSummary();
  };

  function renderInformationTree(tree) {
    if (!informationTreeContainer) return;
    informationTreeContainer.replaceChildren();
    const school = getSelectedSchool();
    const scopes = Object.entries(tree.children).filter(([name]) =>
      name === 'District' || name === 'Shared Resources' || name === school
    );
    if (!scopes.length) {
      informationTreeContainer.textContent = 'No resources are available for this school.';
      return;
    }

    const addNode = (parent, name, node, depth) => {
      const details = document.createElement('details');
      details.className = depth === 0 ? 'tree-group' : 'tree-subcategory';
      const summary = document.createElement('summary');
      summary.textContent = `${name} (${node.count})`;
      details.appendChild(summary);
      details.addEventListener('toggle', () => {
        if (!details.open || details.dataset.loaded) return;
        details.dataset.loaded = 'true';
        const list = document.createElement('ul');
        list.className = 'tree-list';
        Object.entries(node.children || {}).sort(([a], [b]) => a.localeCompare(b)).forEach(([childName, child]) => {
          const item = document.createElement('li');
          addNode(item, childName, child, depth + 1);
          list.appendChild(item);
        });
        (node.resources || []).forEach((resource) => {
          const item = document.createElement('li');
          item.className = 'tree-resource';
          const link = document.createElement('a');
          link.className = 'tree-resource-link';
          link.href = resource.url;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          link.textContent = resource.title;
          link.dataset.resourceId = resource.id;
          item.appendChild(link);
          list.appendChild(item);
        });
        details.appendChild(list);
      });
      parent.appendChild(details);
    };

    scopes.sort(([a], [b]) => a.localeCompare(b)).forEach(([name, node]) => {
      addNode(informationTreeContainer, name, node, 0);
    });
  }

  const loadInformationTree = async (user, version) => {
    informationTreeContainer.textContent = 'Loading information tree...';
    try {
      const response = await fetch('/api/information-tree', {
        headers: { 'X-Expected-User': user.user_id },
      });
      if (!response.ok) throw new Error(`Information tree request failed: ${response.status}`);
      const tree = await response.json();
      if (version !== authVersion) return;
      informationTreeData = tree;
      renderInformationTree(tree);
    } catch (error) {
      console.error('Unable to load information tree:', error);
      if (version === authVersion) {
        informationTreeContainer.textContent = 'Unable to load information tree. Reload the page to try again.';
      }
    }
  };

  const buildAssistantReply = (question) => {
    const topic = topicValue();
    const school = getSelectedSchool();
    const lowerQuestion = question.toLowerCase();

    if (lowerQuestion.includes('form') || lowerQuestion.includes('clearance') || lowerQuestion.includes('application')) {
      return {
        text: `I found the relevant ${topic.toLowerCase()} information for ${school}.`,
        table: {
          rows: [
            { label: 'School', value: school },
            { label: 'Topic', value: topic },
            { label: 'Resource', value: 'Athletic Pre-Participation Clearance Form' },
          ],
        },
      };
    }

    if (lowerQuestion.includes('deadline') || lowerQuestion.includes('due') || lowerQuestion.includes('when')) {
      return {
        text: `For ${school}, the most relevant ${topic.toLowerCase()} deadline depends on the specific item. Here’s the current guidance:`,
        table: {
          rows: [
            { label: 'School', value: school },
            { label: 'Topic', value: topic },
            { label: 'Status', value: 'Updated for the current school year' },
          ],
        },
      };
    }

    return {
      text: `I checked the ${topic.toLowerCase()} guidance for ${school}. Here is the most relevant summary:`,
      table: {
        rows: [
          { label: 'School', value: school },
          { label: 'Topic', value: topic },
          { label: 'Answer', value: 'Please review the official school page for the most current details.' },
        ],
      },
    };
  };

  const renderMessage = (role, content, table, timestamp) => {
    if (!chatWindow) {
      return;
    }

    const messageRow = document.createElement('div');
    messageRow.className = `message-row ${role === 'user' ? 'user-row' : 'assistant-row'}`;

    if (role === 'assistant') {
      const avatar = document.createElement('div');
      avatar.className = 'assistant-avatar';
      avatar.setAttribute('aria-label', 'Assistant message');

      const logo = document.createElement('img');
      logo.src = '/static/assets/logo.jpg';
      logo.alt = 'Assistant logo';
      logo.className = 'assistant-avatar-image';
      avatar.appendChild(logo);

      messageRow.appendChild(avatar);
    }

    const bubble = document.createElement(role === 'user' ? 'div' : 'div');
    bubble.className = role === 'user' ? 'user-bubble' : 'assistant-card';
    bubble.textContent = content;

    if (role === 'assistant' && table) {
      const tableWrap = document.createElement('div');
      tableWrap.className = 'result-table';
      tableWrap.setAttribute('role', 'table');

      const header = document.createElement('div');
      header.className = 'table-header';
      header.setAttribute('role', 'row');
      header.innerHTML = '<div role="columnheader">Field</div><div role="columnheader">Value</div>';

      const rows = document.createElement('div');
      rows.className = 'table-rows';

      table.rows.forEach((row) => {
        const tableRow = document.createElement('div');
        tableRow.className = 'table-row';
        tableRow.setAttribute('role', 'row');
        tableRow.innerHTML = `
          <div role="cell">${row.label}</div>
          <div role="cell">${row.value}</div>
        `;
        rows.appendChild(tableRow);
      });

      tableWrap.appendChild(header);
      tableWrap.appendChild(rows);
      bubble.appendChild(tableWrap);
    }

    const time = document.createElement('div');
    time.className = 'timestamp';
    time.textContent = createTimeStamp(timestamp);

    if (role === 'user') {
      messageRow.appendChild(bubble);
      messageRow.appendChild(time);
    } else {
      const contentWrap = document.createElement('div');
      contentWrap.className = 'assistant-content';
      const intro = document.createElement('p');
      intro.textContent = content;
      contentWrap.appendChild(intro);
      if (table) {
        const tableWrap = document.createElement('div');
        tableWrap.className = 'result-table';
        tableWrap.setAttribute('role', 'table');
        const header = document.createElement('div');
        header.className = 'table-header';
        header.setAttribute('role', 'row');
        header.innerHTML = '<div role="columnheader">Field</div><div role="columnheader">Value</div>';
        const rows = document.createElement('div');
        rows.className = 'table-rows';

        table.rows.forEach((row) => {
          const tableRow = document.createElement('div');
          tableRow.className = 'table-row';
          tableRow.setAttribute('role', 'row');
          tableRow.innerHTML = `
            <div role="cell">${row.label}</div>
            <div role="cell">${row.value}</div>
          `;
          rows.appendChild(tableRow);
        });

        tableWrap.appendChild(header);
        tableWrap.appendChild(rows);
        contentWrap.appendChild(tableWrap);
      }
      bubble.innerHTML = '';
      bubble.appendChild(contentWrap);
      messageRow.appendChild(bubble);
    }

    chatWindow.appendChild(messageRow);
    chatWindow.scrollTop = chatWindow.scrollHeight;
  };

  // One rating form for every way staff use the tool: search results, searches with no
  // match, and Information Tree links. Feedback is tied to a stable resource ID.
  const createFeedbackForm = ({ resourceId, accessMethod, query = '', topic = topicValue(), labelText }) => {
    const form = document.createElement('form');
    form.className = 'feedback-form';

    const label = document.createElement('label');
    label.textContent = labelText;

    const rating = document.createElement('input');
    rating.type = 'hidden';
    rating.value = '';

    const starGroup = document.createElement('div');
    starGroup.className = 'star-rating';
    starGroup.setAttribute('role', 'group');
    starGroup.setAttribute('aria-label', 'Star rating');

    const ratingText = document.createElement('span');
    ratingText.className = 'rating-text';
    ratingText.textContent = 'Select a rating';

    const ratingLabels = [
      '',
      'Not helpful',
      'Slightly helpful',
      'Somewhat helpful',
      'Helpful',
      'Very helpful'
    ];

    const stars = [];

    const paintStars = (value) => {
      stars.forEach((star, index) => {
        star.classList.toggle('selected', index < value);
      });
    };

    for (let i = 1; i <= 5; i++) {
      const star = document.createElement('button');

      star.type = 'button';
      star.className = 'rating-star';
      star.textContent = '★';

      star.setAttribute('aria-label', `${i} out of 5 stars`);
      star.setAttribute('aria-pressed', 'false');

      star.addEventListener('click', () => {
        rating.value = String(i);
        ratingText.textContent = ratingLabels[i];

        stars.forEach((button, index) => {
          button.setAttribute(
            'aria-pressed',
            String(index + 1 === i)
          );
        });

        paintStars(i);
      });

      star.addEventListener('mouseenter', () => {
        paintStars(i);
      });

      stars.push(star);
      starGroup.appendChild(star);
    }

    starGroup.addEventListener('mouseleave', () => {
      paintStars(Number(rating.value));
    });

    starGroup.appendChild(ratingText);

    const comment = document.createElement('textarea');
    comment.maxLength = 1500;
    comment.rows = 2;
    comment.placeholder = 'Optional comment (please do not include personal information)';
    comment.setAttribute('aria-label', 'Optional feedback comment');

    const submit = document.createElement('button');
    submit.type = 'submit';
    submit.textContent = 'Submit feedback';

    const status = document.createElement('span');
    status.setAttribute('role', 'status');

    form.append(label, rating, starGroup, comment, submit, status);

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!rating.value) {
        status.textContent = 'Please choose a star rating.';
        stars[0].focus();
        return;
      }
      submit.disabled = true;
      status.textContent = 'Submitting…';
      try {
        const response = await fetch('/api/feedback', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Expected-User': currentUserId },
          body: JSON.stringify({
            resource_id: resourceId,
            rating: Number(rating.value),
            comment: comment.value,
            access_method: accessMethod,
            query,
            topic,
          }),
        });
        if (!response.ok) {
          const detail = await response.json().catch(() => ({}));
          throw new Error(typeof detail.detail === 'string' ? detail.detail : `HTTP ${response.status}`);
        }
        form.replaceChildren(document.createTextNode('Thank you for your feedback.'));
      } catch (error) {
        console.error('Feedback submission failed:', error);
        status.textContent = 'Unable to save feedback. Please try again.';
        submit.disabled = false;
      }
    });

    return form;
  };

  const renderNoMatch = (question, topic, timestamp) => {
    renderMessage('assistant', 'I could not find a matching MPS resource.', null, timestamp);
    const lastBubble = chatWindow?.lastElementChild?.querySelector('.assistant-card');
    if (lastBubble) {
      lastBubble.appendChild(createFeedbackForm({
        resourceId: 'SEARCH-NO-MATCH',
        accessMethod: 'search',
        query: question,
        topic,
        labelText: 'How helpful was this answer? Your rating tells administrators what is missing.',
      }));
      chatWindow.scrollTop = chatWindow.scrollHeight;
    }
  };

  const renderResourceResults = (results, query = '', topic = topicValue(), timestamp) => {
    if (!chatWindow) {
      return;
    }

    const messageRow = document.createElement('div');
    messageRow.className = 'message-row assistant-row';

    // Assistant avatar
    const avatar = document.createElement('div');
    avatar.className = 'assistant-avatar';
    avatar.setAttribute('aria-label', 'Assistant message');

    const logo = document.createElement('img');
    logo.src = '/static/assets/logo.jpg';
    logo.alt = 'Assistant logo';
    logo.className = 'assistant-avatar-image';

    avatar.appendChild(logo);
    messageRow.appendChild(avatar);

    // Main response container
    const contentWrap = document.createElement('div');
    contentWrap.className = 'assistant-content';

    const bubble = document.createElement('div');
    bubble.className = 'assistant-card';

    const intro = document.createElement('p');
    intro.textContent = `I found ${results.length} ${
      results.length === 1 ? 'resource' : 'resources'
    } that may help:`;

    bubble.appendChild(intro);

    // Container for all resource cards
    const resultsContainer = document.createElement('div');
    resultsContainer.className = 'resource-results';

    results.forEach((result) => {
      const card = document.createElement('div');
      card.className = 'resource-card';

      const heading = document.createElement('div');
      heading.className = 'resource-heading';
      const title = document.createElement('h3');
      title.className = 'resource-title';

      const titleLink = document.createElement('a');
      titleLink.href = result.source_url;
      titleLink.target = '_blank';
      titleLink.rel = 'noopener noreferrer';
      titleLink.textContent = `${result.resource_name} ↗`;

      title.appendChild(titleLink);
      heading.appendChild(title);

      if (result.resource_id) {
        const bookmark = document.createElement('button');
        bookmark.type = 'button';
        bookmark.className = 'bookmark-button';
        bookmark.dataset.resourceId = result.resource_id;
        bookmark.dataset.resourceName = result.resource_name;
        bookmark.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M6 3.5h12v17l-6-4-6 4z"></path></svg>';
        bookmark.addEventListener('click', () => toggleBookmark(result.resource_id));
        heading.appendChild(bookmark);
        updateBookmarkButton(bookmark);
      }

      const category = document.createElement('div');
      category.className = 'resource-category';
      category.textContent =
        `${result.category} › ${result.subcategory}`;
      if (result.topic_match) {
        const badge = document.createElement('span');
        badge.className = 'topic-badge';
        badge.textContent = `Matches topic: ${topic}`;
        category.append(' ', badge);
      }

      const metadata = document.createElement('div');
      metadata.className = 'resource-metadata';

      const school = document.createElement('span');
      school.textContent = result.scope_name || '';

      const type = document.createElement('span');
      const typeLabels = {
        'Web page/direct link': 'Webpage',
        'Google Drive document': 'Google Drive',
        'Microsoft Office document': 'Office document',
        'Image/media resource': 'Media',
        'Directory/contact listing': 'Directory'
      };

      type.textContent =
        typeLabels[result.resource_type] ||
        result.resource_type || '';

      metadata.append(school, type);
      card.append(heading, metadata, category);

      // Feedback is associated with a stable catalog ID, never with a display title.
      if (result.resource_id) {
        const feedback = document.createElement('details');
        feedback.className = 'resource-feedback';

        const summary = document.createElement('summary');
        summary.textContent = 'Rate this resource';

        feedback.appendChild(summary);

        feedback.appendChild(createFeedbackForm({
          resourceId: result.resource_id,
          accessMethod: 'search',
          query,
          topic,
          labelText: 'How helpful was finding this resource?',
        }));

        card.appendChild(feedback);
      }

      resultsContainer.appendChild(card);
    });

    bubble.appendChild(resultsContainer);
    contentWrap.appendChild(bubble);

    const time = document.createElement('div');
    time.className = 'timestamp';
    time.textContent = createTimeStamp(timestamp);

    contentWrap.appendChild(time);
    messageRow.appendChild(contentWrap);

    chatWindow.appendChild(messageRow);
    chatWindow.scrollTop = chatWindow.scrollHeight;
  };

  const renderExchangeReply = (data, question, topic) => {
    if (data.blocked) {
      renderMessage('assistant', 'I cannot provide student images or private student information.', null, data.created_at);
    } else if (!data.results || data.results.length === 0) {
      renderNoMatch(question, topic, data.created_at);
    } else {
      renderResourceResults(data.results, question, topic, data.created_at);
    }
  };

  const showLoadingIndicator = () => {
    const messageRow = document.createElement('div');
    messageRow.className = 'message-row assistant-row';

    messageRow.innerHTML = `
      <div class="assistant-avatar">
        <img src="/static/assets/logo.jpg"
            alt="Assistant logo"
            class="assistant-avatar-image">
      </div>
      <div class="assistant-card" role="status">
        <div class="loading-dots" aria-hidden="true">
          <span></span>
          <span></span>
          <span></span>
        </div>
        <div class="loading-text">
          Searching MPS resources...
        </div>
      </div>
    `;

    chatWindow.appendChild(messageRow);
    chatWindow.scrollTop = chatWindow.scrollHeight;

    return messageRow;
  };

  const addAssistantReply = async (question, version, userId) => {
    // Remember the topic at the moment of the search, even if it is changed later.
    const searchTopic = topicValue();
    const searchSchool = getSelectedSchool();
    const loadingIndicator = showLoadingIndicator();
    try {
      const response = await fetch('/api/search', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Expected-User': userId
        },
        body: JSON.stringify({
          query: question,
          topic: searchTopic,
          school: searchSchool === 'District'
            ? null
            : searchSchool,
          conversation_id: currentConversationId,
        })
      });

      if (!response.ok) throw new Error(`Search request failed: ${response.status}`);

      const data = await response.json();
      if (version !== authVersion) return;
      currentConversationId = data.conversation_id;
      renderExchangeReply(data, question, searchTopic);
      await loadConversations(version, userId);

    } catch (error) {
      console.error(error);
      if (version === authVersion) {
        renderMessage('assistant', 'The search failed or your session changed. Reload to check your history before retrying.', null);
      }
    } finally {
      loadingIndicator.remove();
      if (version === authVersion) setComposerEnabled(true);
    }
  };

  const seedWelcomeMessage = () => {
    if (!chatWindow || chatWindow.children.length > 0) {
      return;
    }

    renderMessage('assistant', 'Welcome! Search for MPS staff resources using a question or keywords. Select a school or topic to narrow your results.', null);
  };

  const syncTopicSummary = () => {
    if (topicSummary) {
      topicSummary.textContent = topicValue();
    }
    topicItems.forEach((item) => item.classList.toggle('active', item.dataset.topic === topicValue()));
  };

  const syncSchoolSummary = () => {
    const selectedSchool = getSelectedSchool();
    if (schoolSummary) {
      schoolSummary.textContent = selectedSchool;
    }
    getSchoolItems().forEach((item) => item.classList.toggle('active', item.dataset.school === selectedSchool));

    if (informationTreeData) {
      renderInformationTree(informationTreeData);
    }
  };

  const renderConversations = () => {
    chatHistory.replaceChildren();
    conversations.forEach((conversation) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'history-item';
      button.classList.toggle('active', conversation.id === currentConversationId);
      button.textContent = conversation.id === 'legacy' ? `Previous chat: ${conversation.title}` : conversation.title;
      button.setAttribute('aria-pressed', String(conversation.id === currentConversationId));
      button.disabled = !chatControlsEnabled;
      button.addEventListener('click', () => openConversation(conversation.id));
      chatHistory.appendChild(button);
    });
  };

  const loadConversations = async (version, userId) => {
    try {
      const response = await fetch('/api/chat/conversations', { headers: { 'X-Expected-User': userId } });
      if (!response.ok) throw new Error(`Chat list request failed: ${response.status}`);
      const data = await response.json();
      if (version !== authVersion) return;
      conversations = data.conversations;
      renderConversations();
      chatHistoryStatus.textContent = conversations.length ? '' : 'No saved chats yet.';
    } catch (error) {
      console.error('Unable to load chats:', error);
      if (version === authVersion) chatHistoryStatus.textContent = 'Unable to load chats. Reload to try again.';
    }
  };

  const openConversation = async (conversationId) => {
    const version = authVersion;
    setComposerEnabled(false);
    try {
      const response = await fetch(`/api/chat/conversations/${encodeURIComponent(conversationId)}`, {
        headers: { 'X-Expected-User': currentUserId },
      });
      if (!response.ok) throw new Error(`Chat request failed: ${response.status}`);
      const data = await response.json();
      if (version !== authVersion) return;
      currentConversationId = conversationId;
      chatWindow.replaceChildren();
      data.exchanges.forEach((exchange) => {
        renderMessage('user', exchange.query, null, exchange.created_at);
        renderExchangeReply(exchange, exchange.query, exchange.topic);
      });
      renderConversations();
      chatHistoryStatus.textContent = '';
    } catch (error) {
      console.error('Unable to load chat:', error);
      if (version === authVersion) chatHistoryStatus.textContent = 'Unable to open chat. Please try again.';
    } finally {
      if (version === authVersion) setComposerEnabled(true);
    }
  };

  const updateBookmarkButton = (button) => {
    const saved = bookmarks.some((item) => item.resource_id === button.dataset.resourceId);
    const label = `${saved ? 'Remove bookmark' : 'Bookmark'}: ${button.dataset.resourceName}`;
    button.setAttribute('aria-label', label);
    button.title = label;
    button.setAttribute('aria-pressed', String(saved));
    button.disabled = !bookmarksLoaded || bookmarkBusy;
  };

  const renderBookmarks = () => {
    bookmarksContainer.replaceChildren();
    bookmarks.forEach((resource) => {
      const item = document.createElement('div');
      item.className = 'bookmark-item';
      const label = document.createElement(resource.source_url ? 'a' : 'span');
      label.textContent = resource.resource_name;
      if (resource.source_url) {
        label.href = resource.source_url;
        label.target = '_blank';
        label.rel = 'noopener noreferrer';
      }
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'bookmark-remove';
      remove.textContent = 'Remove';
      remove.setAttribute('aria-label', `Remove bookmark: ${resource.resource_name}`);
      remove.disabled = !bookmarksLoaded || bookmarkBusy;
      remove.addEventListener('click', () => toggleBookmark(resource.resource_id));
      item.append(label, remove);
      bookmarksContainer.appendChild(item);
    });
    document.querySelectorAll('.bookmark-button').forEach(updateBookmarkButton);
  };

  const loadBookmarks = async (version, userId) => {
    try {
      const response = await fetch('/api/bookmarks', { headers: { 'X-Expected-User': userId } });
      if (!response.ok) throw new Error(`Bookmarks request failed: ${response.status}`);
      const data = await response.json();
      if (version !== authVersion) return;
      bookmarks = data.bookmarks;
      bookmarksLoaded = true;
      bookmarksStatus.textContent = bookmarks.length ? '' : 'No bookmarks yet.';
    } catch (error) {
      console.error('Unable to load bookmarks:', error);
      if (version === authVersion) {
        bookmarksLoaded = false;
        bookmarksStatus.textContent = 'Unable to load bookmarks. Reload to try again.';
      }
    }
    if (version === authVersion) renderBookmarks();
  };

  const toggleBookmark = async (resourceId) => {
    if (bookmarkBusy || !bookmarksLoaded) return;
    const version = authVersion;
    const userId = currentUserId;
    const saved = bookmarks.some((item) => item.resource_id === resourceId);
    bookmarkBusy = true;
    renderBookmarks();
    try {
      const response = await fetch(`/api/bookmarks/${encodeURIComponent(resourceId)}`, {
        method: saved ? 'DELETE' : 'PUT',
        headers: { 'X-Expected-User': userId },
      });
      if (!response.ok) throw new Error(`Bookmark request failed: ${response.status}`);
      if (version === authVersion) await loadBookmarks(version, userId);
    } catch (error) {
      console.error('Unable to save bookmark:', error);
      if (version === authVersion) bookmarksStatus.textContent = 'Unable to update bookmark. Please try again.';
    } finally {
      if (version === authVersion) {
        bookmarkBusy = false;
        renderBookmarks();
      }
    }
  };

  newChatButton.addEventListener('click', () => {
    currentConversationId = null;
    chatWindow.replaceChildren();
    seedWelcomeMessage();
    renderConversations();
    questionInput.focus();
  });

  const showApplication = async (user) => {
    const version = ++authVersion;
    currentUserId = user.user_id;
    adminDashboardButton.hidden = user.role !== 'administrator';
    currentUser.textContent = user.display_name;
    profileDetails.replaceChildren();
    [
      ['Email', user.email],
      ['Role', user.role],
      ['School', user.school],
    ].forEach(([label, value]) => {
      if (value) {
        const row = document.createElement('div');
        row.textContent = `${label}: ${value}`;
        profileDetails.appendChild(row);
      }
    });
    loginScreen.hidden = true;
    application.hidden = false;
    chatWindow.replaceChildren();
    currentConversationId = null;
    conversations = [];
    bookmarks = [];
    bookmarksLoaded = false;
    bookmarkBusy = false;
    renderConversations();
    renderBookmarks();
    setComposerEnabled(false);
    informationTreeData = null;
    loadInformationTree(user, version);

    await Promise.all([loadConversations(version, user.user_id), loadBookmarks(version, user.user_id)]);
    if (version !== authVersion) return;
    if (conversations.length) {
      await openConversation(conversations[0].id);
    } else {
      seedWelcomeMessage();
      setComposerEnabled(true);
    }
  };


  const showLogin = () => {
    application.hidden = true;
    loginScreen.hidden = false;
    adminDashboardButton.hidden = true;
    informationTreeData = null;
    informationTreeContainer.replaceChildren();
  };

  const checkAuthentication = async () => {
    loginButton.disabled = true;
    document.getElementById('login-error').textContent = '';
    try {
      const response = await fetch('/api/auth/me');
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          typeof data?.detail === 'string'
            ? data.detail
            : `Unable to load your profile (HTTP ${response.status}). Please try again or contact your administrator.`
        );
      }
      if (!data || typeof data.authenticated !== 'boolean') {
        throw new Error('Unable to load your profile: the server returned an invalid response.');
      }

      if (data.authenticated) {
        await showApplication(data.user);
      } else {
        showLogin();
      }

    } catch (error) {
      console.error('Authentication check failed:', error);
      showLogin();
      document.getElementById('login-error').textContent = error.message || 'Unable to load your profile.';
    } finally {
      loginButton.disabled = false;
    }
  };

  const login = () => {
    loginButton.disabled = true;
    window.location.assign('/api/auth/login');
  };

  loginButton.addEventListener('click', login);
  const handleTreeLink = (event) => {
    const link = event.target.closest('a[data-resource-id]');
    if (link && (event.type === 'click' || event.button === 1)) showTreeFeedback(link);
  };
  informationTreeContainer.addEventListener('click', handleTreeLink);
  informationTreeContainer.addEventListener('auxclick', handleTreeLink);

  checkAuthentication();

  adminDashboardButton.addEventListener('click', () => {
    window.location.href = '/api/admin';
  });

  const logoutButton = document.getElementById('logout-button');

  const logout = async () => {
    ++authVersion;
    setComposerEnabled(false);
    try {
      const response = await fetch('/api/auth/logout', {
        method: 'POST'
      });
      if (!response.ok) throw new Error(`Logout failed: ${response.status}`);
      const data = await response.json();
      currentUserId = null;
      chatWindow.replaceChildren();
      if (data.logout_url) {
        window.location.assign(data.logout_url);
        return;
      }
      showLogin();

    } catch (error) {
      console.error('Logout failed:', error);
      alert('Unable to sign out. Reload the page and try again.');
    }
  };

logoutButton.addEventListener('click', logout);

  topicItems.forEach((item) => {
    item.addEventListener('click', () => {
      topicItems.forEach((menuItem) => menuItem.classList.toggle('active', menuItem === item));
      syncTopicSummary();
      if (topicDropdown) {
        topicDropdown.removeAttribute('open');
      }
    });
  });

  if (resetFiltersButton) {
    resetFiltersButton.addEventListener('click', () => {
      const defaultTopic = 'General';

      topicItems.forEach((item) => item.classList.toggle('active', item.dataset.topic === defaultTopic));
      getSchoolItems().forEach((item) => item.classList.toggle('active', item.dataset.school === defaultSchoolName));
      syncTopicSummary();
      syncSchoolSummary();
      if (topicDropdown) {
        topicDropdown.removeAttribute('open');
      }
      if (schoolDropdown) {
        schoolDropdown.removeAttribute('open');
      }
    });
  }

  if (visitSchoolButton) {
    visitSchoolButton.addEventListener('click', () => {
      const schoolUrl = getSelectedSchoolUrl();
      if (schoolUrl) {
        window.open(schoolUrl, '_blank', 'noopener,noreferrer');
      }
    });
  }

  syncTopicSummary();
  await loadSchoolOptions();

  if (questionForm && questionInput) {
    const sendButton = questionForm.querySelector('button[type="submit"]');

    questionForm.addEventListener('submit', async (event) => {
      event.preventDefault();

      if (sendButton.disabled) {
        return;
      }

      const value = questionInput.value.trim();

      if (!value) {
        questionInput.focus();
        return;
      }

      renderMessage('user', value, null);
      questionInput.value = '';
      questionInput.placeholder = 'Ask a question...';

      setComposerEnabled(false);
      await addAssistantReply(value, authVersion, currentUserId);
    });
  }

  
  // Collect feedback for resources opened through the Information Tree.
  function showTreeFeedback(link) {
    const resourceId = link.dataset.resourceId;
    const resourceName = link.textContent.trim();

    // Keep only one Information Tree feedback panel at a time.
    document.querySelector('#tree-feedback-panel')?.remove();

    const panel = document.createElement('div');
    panel.id = 'tree-feedback-panel';
    panel.className = 'resource-card';

    const heading = document.createElement('h3');
    heading.textContent = `How helpful was ${resourceName}?`;

    panel.append(heading, createFeedbackForm({
      resourceId,
      accessMethod: 'tree',
      labelText: 'Rate how easy it was to find this resource:',
    }));

    chatWindow?.appendChild(panel);
    if (chatWindow) {
      chatWindow.scrollTop = chatWindow.scrollHeight;
    }
  }

});
