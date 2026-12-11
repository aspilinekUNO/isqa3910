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
  const informationTreeContainer = document.getElementById('information-tree');
  const defaultSchoolName = 'District';
  let schoolOptions = [];
  const loginScreen = document.getElementById('login-screen');
  const application = document.getElementById('application');
  const loginButton = document.getElementById('login-button');
  const demoUserSelect = document.getElementById('demo-user');
  const adminDashboardButton = document.getElementById('admin-dashboard-button');

  const getSchoolItems = () => document.querySelectorAll('.school-dropdown .menu-item');

  const createTimeStamp = () => {
    const now = new Date();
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

  const renderMessage = (role, content, table) => {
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
    time.textContent = createTimeStamp();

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

    const rating = document.createElement('select');
    rating.required = true;
    rating.setAttribute('aria-label', 'Star rating');
    [['', 'Select stars'], ['1', '★ 1'], ['2', '★★ 2'], ['3', '★★★ 3'],
      ['4', '★★★★ 4'], ['5', '★★★★★ 5']].forEach(([value, text]) => {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = text;
      rating.appendChild(option);
    });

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

    form.append(label, rating, comment, submit, status);

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!rating.value) {
        status.textContent = 'Please choose a star rating.';
        rating.focus();
        return;
      }
      submit.disabled = true;
      status.textContent = 'Submitting…';
      try {
        const response = await fetch('/api/feedback', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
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

  const showTreeFeedback = (link) => {
    const resourceId = link.dataset.resourceId;
    const resourceName = link.dataset.resourceTitle || link.textContent.trim();
    if (!resourceId || !chatWindow) {
      return;
    }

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

    chatWindow.appendChild(panel);
    chatWindow.scrollTop = chatWindow.scrollHeight;
  };

  const renderInformationTree = (data) => {
    if (!informationTreeContainer) {
      return;
    }
    informationTreeContainer.replaceChildren();

    const resources = data.resources || {};
    (data.categories || []).forEach((category) => {
      const group = document.createElement('details');
      group.className = 'tree-group';

      const categoryLabel = document.createElement('summary');
      categoryLabel.className = 'tree-label';
      categoryLabel.textContent = category.label || 'Uncategorized';
      group.appendChild(categoryLabel);

      const children = document.createElement('ul');
      children.className = 'tree-list';
      (category.children || []).forEach((subcategory) => {
        const subcategoryItem = document.createElement('li');
        const subcategoryDetails = document.createElement('details');
        subcategoryDetails.className = 'tree-subcategory';

        const subcategoryLabel = document.createElement('summary');
        subcategoryLabel.className = 'tree-section';
        subcategoryLabel.textContent = subcategory.label || 'Other';
        subcategoryDetails.appendChild(subcategoryLabel);

        const topics = document.createElement('ul');
        (subcategory.topics || []).forEach((topic) => {
          const topicItem = document.createElement('li');
          const resourceIds = (topic.resource_ids || []).filter(
            (resourceId) => resources[resourceId]
          );
          if (!resourceIds.length) {
            const topicLabel = document.createElement('span');
            topicLabel.className = 'tree-topic-label';
            topicLabel.textContent = topic.label || 'Other';
            const emptyStatus = document.createElement('span');
            emptyStatus.className = 'tree-empty-status';
            emptyStatus.textContent = 'No resources mapped';
            topicItem.append(topicLabel, emptyStatus);
          } else {
            const topicDetails = document.createElement('details');
            topicDetails.className = 'tree-topic';
            const topicLabel = document.createElement('summary');
            topicLabel.className = 'tree-topic-label';
            topicLabel.textContent = topic.label || 'Other';
            topicDetails.appendChild(topicLabel);

            const resourceList = document.createElement('ul');
            resourceList.className = 'tree-resource-list';
            resourceIds.forEach((resourceId) => {
              const resource = resources[resourceId];
              const resourceItem = document.createElement('li');
              resourceItem.className = 'tree-resource';

              const link = document.createElement('a');
              link.href = resource.url;
              link.target = '_blank';
              link.rel = 'noopener noreferrer';
              link.className = 'tree-resource-link';
              link.dataset.resourceId = resource.id;
              link.dataset.resourceTitle = resource.title;
              link.dataset.accessMethod = 'tree';
              link.textContent = resource.title;
              link.addEventListener('click', () => showTreeFeedback(link));
              link.addEventListener('auxclick', (event) => {
                if (event.button === 1) {
                  showTreeFeedback(link);
                }
              });

              const kind = document.createElement('span');
              kind.className = 'tree-resource-kind';
              kind.textContent = resource.link_kind === 'downloadable_document'
                ? 'Downloadable document'
                : resource.link_kind === 'hosted_document'
                  ? 'Hosted document'
                  : 'Webpage';
              resourceItem.append(link, kind);

              if (resource.resource_type) {
                const type = document.createElement('span');
                type.className = 'tree-resource-type';
                type.textContent = resource.resource_type;
                resourceItem.appendChild(type);
              }
              if (resource.description) {
                const description = document.createElement('p');
                description.className = 'tree-resource-description';
                description.textContent = resource.description;
                resourceItem.appendChild(description);
              }
              if (resource.access_uncertain && resource.access_note) {
                const accessNote = document.createElement('p');
                accessNote.className = 'tree-access-note';
                accessNote.textContent = resource.access_note;
                resourceItem.appendChild(accessNote);
              }
              resourceList.appendChild(resourceItem);
            });
            topicDetails.appendChild(resourceList);
            topicItem.appendChild(topicDetails);
          }
          topics.appendChild(topicItem);
        });

        subcategoryDetails.appendChild(topics);
        subcategoryItem.appendChild(subcategoryDetails);
        children.appendChild(subcategoryItem);
      });

      group.appendChild(children);
      informationTreeContainer.appendChild(group);
    });

    if (!informationTreeContainer.children.length) {
      const emptyStatus = document.createElement('p');
      emptyStatus.className = 'tree-status';
      emptyStatus.textContent = 'No information-tree categories are available.';
      informationTreeContainer.appendChild(emptyStatus);
    }

    if (data.missing_resource_ids?.length) {
      console.warn('Information tree references missing resources:', data.missing_resource_ids);
    }
  };

  const loadInformationTree = async () => {
    if (!informationTreeContainer) {
      return;
    }
    try {
      const response = await fetch('/api/information-tree');
      if (!response.ok) {
        throw new Error(`Information tree request failed with status ${response.status}`);
      }
      renderInformationTree(await response.json());
    } catch (error) {
      console.error('Unable to load the information tree:', error);
      informationTreeContainer.replaceChildren();
      const status = document.createElement('p');
      status.className = 'tree-status';
      status.textContent = 'Information tree is currently unavailable.';
      informationTreeContainer.appendChild(status);
    }
  };

  const renderNoMatch = (question, topic) => {
    renderMessage('assistant', 'I could not find a matching MPS resource.', null);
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

  const renderResourceResults = (results, query = '', topic = topicValue()) => {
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
    intro.textContent = 'I found these resources that may help:';

    bubble.appendChild(intro);

    // Container for all resource cards
    const resultsContainer = document.createElement('div');
    resultsContainer.className = 'resource-results';

    results.forEach((result) => {
      const card = document.createElement('div');
      card.className = 'resource-card';

      const title = document.createElement('h3');
      title.className = 'resource-title';
      title.textContent = result.resource_name;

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

      const school = document.createElement('div');
      school.className = 'resource-category';
      school.textContent = result.scope_name || '';

      const description = document.createElement('p');
      description.className = 'resource-description';
      description.textContent = result.description;

      const link = document.createElement('a');
      link.className = 'resource-link';
      link.href = result.source_url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = 'Open Resource ↗';

      card.appendChild(title);
      card.appendChild(category);
      card.appendChild(school);
      card.appendChild(description);
      card.appendChild(link);

      // Feedback is associated with a stable catalog ID, never with a display title.
      if (result.resource_id) {
        card.appendChild(createFeedbackForm({
          resourceId: result.resource_id,
          accessMethod: 'search',
          query,
          topic,
          labelText: 'How helpful was finding this resource?',
        }));
      }

      resultsContainer.appendChild(card);
    });

    bubble.appendChild(resultsContainer);
    contentWrap.appendChild(bubble);

    const time = document.createElement('div');
    time.className = 'timestamp';
    time.textContent = createTimeStamp();

    contentWrap.appendChild(time);
    messageRow.appendChild(contentWrap);

    chatWindow.appendChild(messageRow);
    chatWindow.scrollTop = chatWindow.scrollHeight;
  };

  const addAssistantReply = async (question) => {
    // Remember the topic at the moment of the search, even if it is changed later.
    const searchTopic = topicValue();
    const searchSchool = getSelectedSchool();
    try {
      const response = await fetch('/api/search', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          query: question,
          topic: searchTopic,
          school: searchSchool === 'District'
            ? null
            : searchSchool,
        })
      });

      if (!response.ok) {
        throw new Error('Search request failed');
      }

      const data = await response.json();

      if (data.blocked) {
        renderMessage(
          'assistant',
          'I cannot provide student images or private student information.',
          null
        );
        return;
      }

      if (!data.results || data.results.length === 0) {
        renderNoMatch(question, searchTopic);
        return;
      }

      renderResourceResults(data.results, question, searchTopic);

    } catch (error) {
      console.error(error);

      renderMessage(
        'assistant',
        'I was unable to search MPS resources.',
        null
      );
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
  };

  const showApplication = (user) => {
    loginScreen.hidden = true;
    application.hidden = false;
    adminDashboardButton.hidden = user?.role !== 'administrator';

    console.log('Authenticated user:', user);
    void loadInformationTree();
  };


  const showLogin = () => {
    application.hidden = true;
    loginScreen.hidden = false;
    adminDashboardButton.hidden = true;
  };

  const checkAuthentication = async () => {
    try {
      const response = await fetch('/api/auth/me');

      const data = await response.json();

      if (data.authenticated) {
        showApplication(data.user);
      } else {
        showLogin();
      }

    } catch (error) {
      console.error('Authentication check failed:', error);
      showLogin();
    }
  };

  const login = async () => {
    const userIdentifier = demoUserSelect.value;

    try {
      const response = await fetch('/api/auth/mock-login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          user_identifier: userIdentifier
        })
      });

      if (!response.ok) {
        throw new Error('Login failed');
      }

      const data = await response.json();

      showApplication(data.user);

    } catch (error) {
      console.error(error);
      alert('Unable to sign in.');
    }
  };

  loginButton.addEventListener('click', login);

  checkAuthentication();

  adminDashboardButton.addEventListener('click', () => {
    window.location.href = '/api/admin';
  });

  const logoutButton = document.getElementById('logout-button');

  const logout = async () => {
    try {
      await fetch('/api/auth/logout', {
        method: 'POST'
      });

      showLogin();

    } catch (error) {
      console.error('Logout failed:', error);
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
    questionForm.addEventListener('submit', (event) => {
      event.preventDefault();
      const value = questionInput.value.trim();
      if (!value) {
        questionInput.focus();
        return;
      }

      renderMessage('user', value, null);
      questionInput.value = '';
      questionInput.placeholder = 'Ask a question...';

      addAssistantReply(value);
    });
  }

  seedWelcomeMessage();
});
