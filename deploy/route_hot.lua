function route_hot(tag, timestamp, record)
    local level = record["level"]
    if type(level) == "string" then
        level = string.upper(level)
        if level == "WARNING" or level == "ERROR" or level == "CRITICAL" then
            record["route_hot"] = "true"
            return 1, timestamp, record
        end
    end

    local category = record["category"]
    if type(category) == "string" then
        category = string.lower(category)
        if category == "auth" then
            record["route_hot"] = "true"
            return 1, timestamp, record
        end
        if category == "health" then
            local status_code = tonumber(record["status_code"])
            if status_code ~= nil and status_code >= 400 then
                record["route_hot"] = "true"
                return 1, timestamp, record
            end
        end
    end

    return 0, timestamp, record
end
